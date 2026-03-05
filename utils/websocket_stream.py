"""
gatebot/utils/websocket_stream.py
Real-time WebSocket price streaming for Gate.io
"""

import ssl
import websocket
import threading
import json
import logging
import time
from typing import Callable, Optional

try:
    import certifi
    _SSL_OPTS = {"ca_certs": certifi.where()}
except ImportError:
    _SSL_OPTS = {"cert_reqs": ssl.CERT_NONE}  # fallback: skip verification

logger = logging.getLogger("gatebot.websocket")


class GateIOWebSocket:
    """
    Gate.io WebSocket client for real-time price streaming.
    
    Features:
    - Auto-reconnect
    - Multiple symbol subscriptions
    - Callback-based price updates
    """
    
    def __init__(self, testnet: bool = True):
        self.testnet = testnet
        self.ws: Optional[websocket.WebSocketApp] = None
        self.connected = False
        self.symbols = []
        self.callbacks = []
        self._reconnect_delay = 5
        self._running = False
        self._reconnect_count = 0
        self._MAX_RECONNECTS = 5  # stop after 5 consecutive failures
        
        # Gate.io v3 WebSocket — works for both testnet and live public channels
        self.ws_url = "wss://ws.gate.io/v3/"
        self._msg_id = 1
            
    def subscribe(self, symbols: list, callback: Callable) -> None:
        """
        Subscribe to ticker updates for symbols.
        
        Args:
            symbols: List of symbols (e.g., ["BTC_USDT", "ETH_USDT"])
            callback: Function to call with ticker data
        """
        self.symbols = symbols
        self.callbacks.append(callback)
        
        if not self._running:
            self._start()
            
    def _start(self) -> None:
        """Start WebSocket connection"""
        self._running = True
        self._connect_thread = threading.Thread(target=self._connect_loop, daemon=True)
        self._connect_thread.start()
        
    def _connect_loop(self) -> None:
        """Connection loop with auto-reconnect (max 5 attempts)."""
        while self._running and self._reconnect_count < self._MAX_RECONNECTS:
            try:
                self._reconnect_count += 1
                self._connect()
                # Reset count on successful connection (on_open resets it)
            except Exception as e:
                logger.error(f"WebSocket error: {e}")

            if self._running and self._reconnect_count < self._MAX_RECONNECTS:
                logger.info(f"Reconnecting in {self._reconnect_delay}s... (attempt {self._reconnect_count}/{self._MAX_RECONNECTS})")
                time.sleep(self._reconnect_delay)

        if self._reconnect_count >= self._MAX_RECONNECTS:
            logger.warning("WebSocket: max reconnects reached. Will retry on next pair change.")
                
    def _connect(self) -> None:
        """Establish WebSocket connection"""
        self.ws = websocket.WebSocketApp(
            self.ws_url,
            on_open=self._on_open,
            on_message=self._on_message,
            on_error=self._on_error,
            on_close=self._on_close
        )
        
        self.ws.run_forever(sslopt=_SSL_OPTS)
        
    def _on_open(self, ws) -> None:
        """Connection opened - subscribe to ticker channels (v3 API)"""
        logger.info("WebSocket connected")
        self.connected = True
        self._reconnect_count = 0  # reset on successful connect

        # v3 API: subscribe to all symbols in one message
        params = [s.replace("/", "_") for s in self.symbols]
        subscribe_msg = {
            "id": self._msg_id,
            "method": "ticker.subscribe",
            "params": params
        }
        self._msg_id += 1
        ws.send(json.dumps(subscribe_msg))
        logger.info(f"Subscribed to tickers: {params}")
            
    def _on_message(self, ws, message: str) -> None:
        """Received message - parse and dispatch (v3 API format)"""
        try:
            data = json.loads(message)

            # Handle subscription confirmation: {"id": N, "result": {"status": "success"}}
            if data.get("id") and data.get("result", {}).get("status") == "success":
                logger.info("Ticker subscription confirmed")
                return

            # Handle ticker update: {"method": "ticker.update", "params": ["BTC_USDT", {...}]}
            if data.get("method") == "ticker.update":
                params = data.get("params", [])
                if len(params) < 2:
                    return
                market = params[0]   # e.g. "BTC_USDT"
                ticker = params[1]   # dict with last, high, low, etc.

                last = ticker.get("last", "0")
                change = ticker.get("change", "0")
                parsed = {
                    "symbol": market.replace("_", "/"),
                    "last": float(last) if last else 0.0,
                    "change_pct": float(change) if change else 0.0,
                    "high": float(ticker.get("high", 0) or 0),
                    "low": float(ticker.get("low", 0) or 0),
                    "volume": float(ticker.get("baseVolume", 0) or 0),
                    "timestamp": int(time.time())
                }

                for callback in self.callbacks:
                    try:
                        callback(parsed)
                    except Exception as e:
                        logger.error(f"Callback error: {e}")

        except Exception as e:
            logger.error(f"Message parse error: {e}")
            
    def _on_error(self, ws, error) -> None:
        """WebSocket error"""
        logger.error(f"WebSocket error: {error}")
        self.connected = False
        
    def _on_close(self, ws, close_status_code, close_msg) -> None:
        """WebSocket closed"""
        logger.info(f"WebSocket closed: {close_status_code} - {close_msg}")
        self.connected = False
        
    def disconnect(self) -> None:
        """Disconnect WebSocket"""
        self._running = False
        if self.ws:
            self.ws.close()
        logger.info("WebSocket disconnected")


# Global WebSocket instance
_ws_instance: Optional[GateIOWebSocket] = None


def get_websocket(testnet: bool = True) -> GateIOWebSocket:
    """Get or create global WebSocket instance"""
    global _ws_instance
    if _ws_instance is None:
        _ws_instance = GateIOWebSocket(testnet)
    return _ws_instance


def subscribe_prices(symbols: list, callback: Callable, testnet: bool = True) -> None:
    """
    Subscribe to real-time price updates.
    
    Args:
        symbols: List of symbols (e.g., ["BTC/USDT"])
        callback: Function(price_data: dict)
        testnet: Use testnet endpoint
    """
    ws = get_websocket(testnet)
    ws.subscribe(symbols, callback)
