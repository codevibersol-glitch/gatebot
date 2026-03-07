"""
gatebot/mcp/adapter.py
MCP Data Adapter - Converts MCP responses to bot-compatible formats.

This module provides adapters that transform MCP server responses into
the same format used by the CCXT-based ExchangeWrapper, allowing seamless
switching between MCP and CCXT data sources.
"""

import json
import logging
import threading
import pandas as pd
from typing import Any, Dict, List, Optional, Tuple
from datetime import datetime

from gatebot.mcp.client import GateMCPClient, MCPResponse

logger = logging.getLogger("gatebot.mcp.adapter")


class MCPAdapter:
    """
    Adapts MCP server responses to match ExchangeWrapper interface.
    
    This allows the trading engine to use MCP as a drop-in replacement
    or fallback for CCXT data fetching.
    """
    
    def __init__(self, client: Optional[GateMCPClient] = None):
        self.client = client or GateMCPClient()
        self._initialized = False
    
    def initialize(self) -> bool:
        """Initialize MCP connection."""
        try:
            response = self.client.initialize()
            self._initialized = response.success
            if response.success:
                logger.info(f"MCP Adapter initialized: session={response.session_id}")
            else:
                logger.warning(f"MCP init failed: {response.error}")
            return response.success
        except Exception as e:
            logger.error(f"MCP Adapter init error: {e}")
            return False
    
    def is_connected(self) -> bool:
        """Check if MCP is connected and healthy."""
        return self._initialized and self.client.is_connected()
    
    # ── Market Data ────────────────────────────────────────────────────────
    
    def fetch_ticker(self, symbol: str) -> Optional[dict]:
        """
        Fetch ticker for a symbol (MCP format → CCXT format).
        
        Args:
            symbol: Trading pair in CCXT format (e.g., "BTC/USDT")
            
        Returns:
            Ticker dict in CCXT format or None on error
        """
        # Convert CCXT symbol to Gate format (BTC/USDT → BTC_USDT)
        currency_pair = symbol.replace("/", "_")
        
        response = self.client.get_spot_tickers(currency=currency_pair.split("_")[0])
        
        if not response.success or not response.result:
            logger.debug(f"MCP ticker failed for {symbol}: {response.error}")
            return None
        
        # MCP returns result with content array - extract structured content
        result = response.result
        tickers = None
        
        # Try to get structured content first
        if isinstance(result, dict):
            if "structuredContent" in result:
                tickers = result["structuredContent"].get("tickers", [])
            elif "content" in result:
                # Content array with text field containing JSON
                for item in result["content"]:
                    if isinstance(item, dict) and "text" in item:
                        try:
                            parsed = json.loads(item["text"])
                            tickers = parsed.get("tickers", [])
                            break
                        except json.JSONDecodeError:
                            continue
        
        if not tickers or not isinstance(tickers, list):
            logger.debug(f"No tickers in MCP response for {symbol}")
            return None
        
        # Find matching pair
        for t in tickers:
            if t.get("currency_pair") == currency_pair:
                return self._convert_ticker(t, symbol)
        
        return None
    
    def fetch_tickers(self, symbols: List[str]) -> Dict[str, dict]:
        """Fetch tickers for multiple symbols."""
        result = {}
        for symbol in symbols:
            ticker = self.fetch_ticker(symbol)
            if ticker:
                result[symbol] = ticker
        return result
    
    def fetch_ohlcv(
        self,
        symbol: str,
        timeframe: str = "1h",
        limit: int = 100
    ) -> pd.DataFrame:
        """
        Fetch OHLCV data and return as DataFrame (CCXT-compatible format).

        Args:
            symbol: Trading pair (e.g., "BTC/USDT")
            timeframe: Candle interval
            limit: Number of candles

        Returns:
            DataFrame with columns: open, high, low, close, volume
        """
        currency_pair = symbol.replace("/", "_")
        interval = self._convert_timeframe(timeframe)

        response = self.client.get_spot_candlesticks(
            currency_pair=currency_pair,
            interval=interval,
            limit=limit
        )

        if not response.success or not response.result:
            logger.debug(f"MCP OHLCV failed for {symbol}: {response.error}")
            return pd.DataFrame()

        # MCP returns result with content array - extract structured content
        result = response.result
        candles = None
        
        # Try to get structured content first
        if isinstance(result, dict):
            if "structuredContent" in result:
                candles = result["structuredContent"].get("candlesticks", [])
            elif "content" in result:
                # Content array with text field containing JSON
                for item in result["content"]:
                    if isinstance(item, dict) and "text" in item:
                        try:
                            parsed = json.loads(item["text"])
                            candles = parsed.get("candlesticks", [])
                            break
                        except json.JSONDecodeError:
                            continue
        
        if not candles or not isinstance(candles, list):
            logger.debug(f"No candles in MCP response for {symbol}")
            return pd.DataFrame()

        # Convert MCP candle format to CCXT OHLCV format
        # MCP format: [timestamp, open, high, low, close, volume, ...]
        ohlcv_data = []
        for candle in candles:
            try:
                if isinstance(candle, list):
                    # MCP returns: [timestamp, volume, open, high, low, close, ...]
                    # CCXT expects: [timestamp, open, high, low, close, volume]
                    if len(candle) >= 6:
                        ts = int(candle[0]) * 1000  # Convert seconds to milliseconds
                        ohlcv_data.append([
                            ts,
                            float(candle[2]),  # open
                            float(candle[3]),  # high
                            float(candle[4]),  # low
                            float(candle[5]),  # close
                            float(candle[1]),  # volume
                        ])
                elif isinstance(candle, dict):
                    # Dict format - extract fields
                    ohlcv_data.append([
                        candle.get("timestamp", candle.get("time", 0)),
                        float(candle.get("open", 0)),
                        float(candle.get("high", 0)),
                        float(candle.get("low", 0)),
                        float(candle.get("close", 0)),
                        float(candle.get("volume", 0)),
                    ])
            except (ValueError, TypeError) as e:
                logger.debug(f"Skipping invalid candle: {e}")
                continue
        
        if not ohlcv_data:
            return pd.DataFrame()
        
        # Create DataFrame in CCXT format
        df = pd.DataFrame(ohlcv_data, columns=["ts", "open", "high", "low", "close", "volume"])
        
        # Convert timestamp to datetime
        df["ts"] = pd.to_datetime(df["ts"], unit="ms", errors="coerce")
        if df["ts"].isna().all():
            # Try seconds
            df["ts"] = pd.to_datetime(df["ts"], unit="s", errors="coerce")
        
        df.set_index("ts", inplace=True)
        df = df.astype(float)
        
        return df
    
    def fetch_order_book(self, symbol: str, limit: int = 10) -> dict:
        """
        Fetch order book for a symbol.

        Returns:
            {"bids": [[price, size], ...], "asks": [[price, size], ...]}
        """
        currency_pair = symbol.replace("/", "_")

        response = self.client.get_spot_order_book(
            currency_pair=currency_pair,
            limit=limit
        )

        if not response.success or not response.result:
            logger.debug(f"MCP orderbook failed for {symbol}: {response.error}")
            return {"bids": [], "asks": []}

        # MCP returns result with content array - extract structured content
        result = response.result
        ob_data = None
        
        # Try to get structured content first
        if isinstance(result, dict):
            if "structuredContent" in result:
                ob_data = result["structuredContent"]
            elif "content" in result:
                # Content array with text field containing JSON
                for item in result["content"]:
                    if isinstance(item, dict) and "text" in item:
                        try:
                            ob_data = json.loads(item["text"])
                            break
                        except json.JSONDecodeError:
                            continue
        
        if not ob_data:
            return {"bids": [], "asks": []}
        
        return {
            "bids": ob_data.get("bids", [])[:limit] if isinstance(ob_data.get("bids"), list) else [],
            "asks": ob_data.get("asks", [])[:limit] if isinstance(ob_data.get("asks"), list) else [],
        }
    
    # ── Futures Data ───────────────────────────────────────────────────────
    
    def fetch_futures_ticker(self, contract: str, settle: str = "usdt") -> Optional[dict]:
        """Fetch futures ticker."""
        response = self.client.get_futures_tickers(settle=settle)
        
        if not response.success or not response.result:
            return None
        
        tickers = response.result
        if isinstance(tickers, list):
            for t in tickers:
                if t.get("contract") == contract:
                    return self._convert_futures_ticker(t, contract)
        
        return None
    
    def fetch_futures_ohlcv(
        self,
        contract: str,
        settle: str = "usdt",
        timeframe: str = "1h",
        limit: int = 100
    ) -> pd.DataFrame:
        """Fetch futures OHLCV data."""
        interval = self._convert_timeframe(timeframe)
        
        response = self.client.get_futures_candlesticks(
            contract=contract,
            settle=settle,
            interval=interval,
            limit=limit
        )
        
        if not response.success or not response.result:
            return pd.DataFrame()
        
        candles = response.result
        if not isinstance(candles, list):
            return pd.DataFrame()
        
        ohlcv_data = []
        for candle in candles:
            if isinstance(candle, list):
                ohlcv_data.append(candle)
            elif isinstance(candle, dict):
                ohlcv_data.append([
                    candle.get("timestamp", candle.get("time", 0)),
                    float(candle.get("open", 0)),
                    float(candle.get("high", 0)),
                    float(candle.get("low", 0)),
                    float(candle.get("close", 0)),
                    float(candle.get("volume", 0)),
                ])
        
        if not ohlcv_data:
            return pd.DataFrame()
        
        df = pd.DataFrame(ohlcv_data, columns=["ts", "open", "high", "low", "close", "volume"])
        df["ts"] = pd.to_datetime(df["ts"], unit="ms", errors="coerce")
        if df["ts"].isna().all():
            df["ts"] = pd.to_datetime(df["ts"], unit="s", errors="coerce")
        df.set_index("ts", inplace=True)
        df = df.astype(float)
        
        return df
    
    def get_funding_rate(self, contract: str, settle: str = "usdt", limit: int = 10) -> List[dict]:
        """Get historical funding rates."""
        response = self.client.get_futures_funding_rate(
            contract=contract,
            settle=settle,
            limit=limit
        )
        
        if not response.success or not response.result:
            return []
        
        return response.result if isinstance(response.result, list) else []
    
    # ── Conversion Helpers ─────────────────────────────────────────────────
    
    def _convert_timeframe(self, timeframe: str) -> str:
        """Convert CCXT timeframe to Gate.io interval format."""
        mapping = {
            "1m": "1m",
            "3m": "3m",
            "5m": "5m",
            "15m": "15m",
            "30m": "30m",
            "1h": "1h",
            "2h": "2h",
            "4h": "4h",
            "6h": "6h",
            "12h": "12h",
            "1d": "1d",
            "7d": "7d",
        }
        return mapping.get(timeframe, "1h")
    
    def _convert_ticker(self, mcp_ticker: dict, symbol: str) -> dict:
        """Convert MCP ticker to CCXT format."""
        last = float(mcp_ticker.get("last", 0))
        bid = float(mcp_ticker.get("bid", 0))
        ask = float(mcp_ticker.get("ask", 0))
        high = float(mcp_ticker.get("high_24h", 0))
        low = float(mcp_ticker.get("low_24h", 0))
        volume = float(mcp_ticker.get("volume_24h", 0))
        change = float(mcp_ticker.get("change_percentage", 0))
        
        return {
            "symbol": symbol,
            "timestamp": int(datetime.now().timestamp() * 1000),
            "datetime": datetime.now().isoformat(),
            "high": high,
            "low": low,
            "bid": bid,
            "ask": ask,
            "last": last,
            "close": last,
            "baseVolume": volume,
            "quoteVolume": None,
            "info": mcp_ticker,
            "changePercentage": change,
        }
    
    def _convert_futures_ticker(self, mcp_ticker: dict, contract: str) -> dict:
        """Convert MCP futures ticker to CCXT format."""
        last = float(mcp_ticker.get("last", 0))
        mark_price = float(mcp_ticker.get("mark_price", last))
        index_price = float(mcp_ticker.get("index_price", last))
        
        return {
            "symbol": contract,
            "timestamp": int(datetime.now().timestamp() * 1000),
            "datetime": datetime.now().isoformat(),
            "last": last,
            "mark": mark_price,
            "index": index_price,
            "info": mcp_ticker,
        }
    
    def get_stats(self) -> dict:
        """Get MCP client statistics."""
        return self.client.get_stats()


# ── Global Adapter Instance ────────────────────────────────────────────────

_adapter: Optional[MCPAdapter] = None
_adapter_lock = threading.Lock()


def get_adapter() -> MCPAdapter:
    """Get or create the global MCP adapter instance."""
    global _adapter
    if _adapter is None:
        with _adapter_lock:
            if _adapter is None:
                _adapter = MCPAdapter()
    return _adapter


def initialize_adapter() -> bool:
    """Initialize the global MCP adapter."""
    adapter = get_adapter()
    return adapter.initialize()


def is_mcp_available() -> bool:
    """Check if MCP is available and healthy."""
    adapter = get_adapter()
    return adapter.is_connected()

