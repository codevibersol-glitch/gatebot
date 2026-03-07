"""
gatebot/mcp/client.py
Gate MCP Protocol Client - Direct HTTP communication with Gate MCP server.

This module provides a native MCP client that communicates with the Gate.io MCP server
via HTTP, bypassing the need for local MCP proxy for data fetching operations.
"""

import json
import logging
import time
import urllib.error
import urllib.request
import ssl
from typing import Any, Dict, List, Optional, Tuple
from dataclasses import dataclass, field
import threading

logger = logging.getLogger("gatebot.mcp")

# Gate MCP Server URL
MCP_SERVER_URL = "https://api.gatemcp.ai/mcp"
DEFAULT_TIMEOUT = 3  # Reduced from 5 to prevent blocking (3 seconds max)


@dataclass
class MCPResponse:
    """Represents an MCP protocol response."""
    success: bool
    result: Any = None
    error: Optional[str] = None
    session_id: Optional[str] = None


class GateMCPClient:
    """
    Native MCP client for Gate.io API access.
    
    Supports:
    - Spot market data (tickers, orderbook, klines, trades)
    - Futures market data
    - Account operations (balance, positions, orders)
    - Funding rates and premium index
    """
    
    def __init__(self, timeout: int = DEFAULT_TIMEOUT):
        self.timeout = timeout
        self.session_id: Optional[str] = None
        self.request_id: int = 0
        self._lock = threading.Lock()
        self._initialized: bool = False
        self._last_error: Optional[str] = None
        self._error_count: int = 0
        self._success_count: int = 0
        
        # Circuit breaker pattern - auto-disable after repeated failures
        self._consecutive_failures: int = 0
        self._max_failures: int = 2  # Reduced from 3 - disable faster
        self._disabled_until: Optional[float] = None
        self._disable_duration: float = 120.0  # Increased to 120 seconds (2 min)
        self._permanently_disabled: bool = False  # Manual override
        
    # ── Connection Management ──────────────────────────────────────────────
    
    def initialize(self) -> MCPResponse:
        """Initialize MCP session with the server."""
        # Reset circuit breaker if attempting reconnection
        if self._disabled_until is not None:
            self._disabled_until = None
            self._consecutive_failures = 0
            logger.info("MCP circuit breaker reset for reconnection attempt")
        
        request = {
            "jsonrpc": "2.0",
            "id": self._next_id(),
            "method": "initialize",
            "params": {
                "protocolVersion": "2024-11-05",
                "capabilities": {},
                "clientInfo": {
                    "name": "gatebot",
                    "version": "2.0.0"
                }
            }
        }
        
        response = self._send_request(request)
        
        if response.success and response.result:
            self._initialized = True
            self.session_id = response.session_id
            logger.info(f"MCP initialized: session={self.session_id}")
            
        return response
    
    def reset(self) -> None:
        """Reset MCP client state and circuit breaker."""
        self._initialized = False
        self.session_id = None
        self._consecutive_failures = 0
        self._disabled_until = None
        self._error_count = 0
        logger.info("MCP client reset")
    
    def is_connected(self) -> bool:
        """Check if MCP client is initialized and healthy."""
        # Check if permanently disabled
        if self._permanently_disabled:
            return False
        
        # Check if circuit breaker is tripped
        if self._disabled_until is not None:
            if time.time() < self._disabled_until:
                return False
            else:
                # Reset after timeout
                self._disabled_until = None
                self._consecutive_failures = 0
                logger.info("MCP circuit breaker reset, retrying...")
        
        # For new connections, just check error count
        # For established connections, also check initialized flag
        if self._initialized:
            return self._error_count < 5
        else:
            # Not yet initialized - allow connection attempt if circuit breaker is clear
            return self._error_count < 5
    
    def disable(self) -> None:
        """Permanently disable MCP client."""
        self._permanently_disabled = True
        self._disabled_until = None
        self._consecutive_failures = 0
        logger.warning("MCP client manually disabled")
    
    def _record_success(self) -> None:
        """Record a successful MCP call."""
        self._consecutive_failures = 0
        self._success_count += 1
        self._error_count = max(0, self._error_count - 1)  # Gradually reduce error count
    
    def _record_failure(self, error: str) -> None:
        """Record a failed MCP call, trip circuit breaker if needed."""
        with self._lock:
            self._consecutive_failures += 1
            self._error_count += 1
            self._last_error = error
            
            # Trip circuit breaker after 2 failures
            if self._consecutive_failures >= self._max_failures:
                self._disabled_until = time.time() + self._disable_duration
                logger.warning(
                    f"⚠️  MCP circuit breaker TRIPPED after {self._consecutive_failures} failures. "
                    f"Disabled for 2 minutes. Use CCXT fallback."
                )
            
            # Permanently disable after 6 total failures (3 circuit breaker trips)
            if self._error_count >= 6:
                self._permanently_disabled = True
                logger.error(
                    "🚫 MCP PERMANENTLY DISABLED after 6 failures. "
                    "Restart bot or set use_mcp=False to re-enable."
                )
    
    def get_stats(self) -> dict:
        """Get MCP client statistics."""
        total = self._success_count + self._error_count
        success_rate = (self._success_count / total * 100) if total > 0 else 0
        
        # Circuit breaker status
        circuit_breaker = "closed"  # Normal operation
        if self._permanently_disabled:
            circuit_breaker = "PERMANENTLY_DISABLED"
        elif self._disabled_until is not None:
            if time.time() < self._disabled_until:
                circuit_breaker = "open"
                remaining = int(self._disabled_until - time.time())
            else:
                circuit_breaker = "resetting"
        
        return {
            "initialized": self._initialized,
            "session_id": self.session_id,
            "success_count": self._success_count,
            "error_count": self._error_count,
            "consecutive_failures": self._consecutive_failures,
            "circuit_breaker": circuit_breaker,
            "success_rate": f"{success_rate:.1f}%",
            "last_error": self._last_error,
            "permanently_disabled": self._permanently_disabled,
        }
    
    # ── Spot Market Data ───────────────────────────────────────────────────
    
    def get_spot_tickers(self, currency: Optional[str] = None) -> MCPResponse:
        """Get spot tickers for all or specific currency."""
        params = {}
        if currency:
            params["currency"] = currency
            
        return self._call_tool("get_spot_tickers", params)
    
    def get_spot_order_book(self, currency_pair: str, limit: int = 10) -> MCPResponse:
        """Get spot order book for a trading pair."""
        return self._call_tool("get_spot_order_book", {
            "currency_pair": currency_pair,
            "limit": limit
        })
    
    def get_spot_candlesticks(
        self,
        currency_pair: str,
        interval: str = "1h",
        limit: int = 100,
        to: Optional[int] = None,
        frm: Optional[int] = None
    ) -> MCPResponse:
        """
        Get spot candlestick (K-line) data.
        
        Args:
            currency_pair: Trading pair (e.g., "BTC_USDT")
            interval: Candle interval (1m, 5m, 15m, 1h, 4h, 1d, etc.)
            limit: Number of candles (max 1000)
            to: End timestamp (unix seconds)
            frm: Start timestamp (unix seconds)
        """
        params = {
            "currency_pair": currency_pair,
            "interval": interval,
            "limit": limit
        }
        if to:
            params["to"] = to
        if frm:
            params["from"] = frm
            
        return self._call_tool("get_spot_candlesticks", params)
    
    def get_spot_trades(self, currency_pair: str, limit: int = 50) -> MCPResponse:
        """Get recent spot trades for a pair."""
        return self._call_tool("get_spot_trades", {
            "currency_pair": currency_pair,
            "limit": limit
        })
    
    def list_currency_pairs(self) -> MCPResponse:
        """List all supported spot trading pairs."""
        return self._call_tool("list_currency_pairs", {})
    
    def get_currency_pair(self, currency_pair: str) -> MCPResponse:
        """Get details for a specific trading pair."""
        return self._call_tool("get_currency_pair", {
            "currency_pair": currency_pair
        })
    
    # ── Futures Market Data ────────────────────────────────────────────────
    
    def list_futures_contracts(self, settle: str = "usdt") -> MCPResponse:
        """List all futures contracts."""
        return self._call_tool("list_futures_contracts", {"settle": settle})
    
    def get_futures_contract(self, contract: str, settle: str = "usdt") -> MCPResponse:
        """Get details for a specific futures contract."""
        return self._call_tool("get_futures_contract", {
            "contract": contract,
            "settle": settle
        })
    
    def get_futures_tickers(self, settle: str = "usdt") -> MCPResponse:
        """Get futures tickers."""
        return self._call_tool("get_futures_tickers", {"settle": settle})
    
    def get_futures_order_book(
        self,
        contract: str,
        settle: str = "usdt",
        limit: int = 10
    ) -> MCPResponse:
        """Get futures order book."""
        return self._call_tool("get_futures_order_book", {
            "contract": contract,
            "settle": settle,
            "limit": limit
        })
    
    def get_futures_candlesticks(
        self,
        contract: str,
        settle: str = "usdt",
        interval: str = "1h",
        limit: int = 100
    ) -> MCPResponse:
        """Get futures candlestick data."""
        return self._call_tool("get_futures_candlesticks", {
            "contract": contract,
            "settle": settle,
            "interval": interval,
            "limit": limit
        })
    
    def get_futures_trades(
        self,
        contract: str,
        settle: str = "usdt",
        limit: int = 50
    ) -> MCPResponse:
        """Get recent futures trades."""
        return self._call_tool("get_futures_trades", {
            "contract": contract,
            "settle": settle,
            "limit": limit
        })
    
    def get_futures_funding_rate(
        self,
        contract: str,
        settle: str = "usdt",
        limit: int = 10
    ) -> MCPResponse:
        """Get historical funding rates."""
        return self._call_tool("get_futures_funding_rate", {
            "contract": contract,
            "settle": settle,
            "limit": limit
        })
    
    def get_futures_premium_index(
        self,
        contract: str,
        settle: str = "usdt",
        interval: str = "1h",
        limit: int = 100
    ) -> MCPResponse:
        """Get futures premium index K-line."""
        return self._call_tool("get_futures_premium_index", {
            "contract": contract,
            "settle": settle,
            "interval": interval,
            "limit": limit
        })
    
    def list_futures_liq_orders(
        self,
        contract: Optional[str] = None,
        settle: str = "usdt",
        limit: int = 50
    ) -> MCPResponse:
        """Get futures liquidation orders."""
        params = {"settle": settle, "limit": limit}
        if contract:
            params["contract"] = contract
        return self._call_tool("list_futures_liq_orders", params)
    
    # ── Internal Methods ───────────────────────────────────────────────────
    
    def _next_id(self) -> int:
        """Generate next request ID."""
        with self._lock:
            self.request_id += 1
            return self.request_id
    
    def _call_tool(self, tool_name: str, params: dict) -> MCPResponse:
        """Call an MCP tool."""
        request = {
            "jsonrpc": "2.0",
            "id": self._next_id(),
            "method": "tools/call",
            "params": {
                "name": tool_name,
                "arguments": params
            }
        }
        return self._send_request(request)
    
    def _send_request(self, request: dict) -> MCPResponse:
        """Send HTTP request to MCP server."""
        # Check circuit breaker before sending
        if not self.is_connected():
            return MCPResponse(
                success=False,
                error="MCP circuit breaker is open"
            )
        
        headers = {
            "Content-Type": "application/json",
            "Accept": "application/json, text/event-stream",
        }
        
        if self.session_id:
            headers["mcp-session-id"] = self.session_id
        
        start_time = time.time()
        
        try:
            data = json.dumps(request).encode("utf-8")
            req = urllib.request.Request(
                url=MCP_SERVER_URL,
                data=data,
                headers=headers,
                method="POST"
            )
            
            # Disable SSL verification (same as gate-mcp-proxy)
            context = ssl.create_default_context()
            context.check_hostname = False
            context.verify_mode = ssl.CERT_NONE
            
            with urllib.request.urlopen(req, timeout=self.timeout, context=context) as resp:
                status = resp.getcode()
                resp_headers = resp.headers
                text = resp.read().decode("utf-8")
                
                elapsed = time.time() - start_time
                logger.debug(f"MCP request completed in {elapsed:.2f}s")

                # Extract session ID if present
                new_session_id = resp_headers.get("mcp-session-id")
                if new_session_id:
                    self.session_id = new_session_id
                
                if 200 <= status < 300:
                    self._record_success()

                    # Parse response
                    try:
                        result = json.loads(text)
                        return MCPResponse(
                            success=True,
                            result=result.get("result"),
                            session_id=self.session_id
                        )
                    except json.JSONDecodeError as e:
                        self._record_failure(f"JSON parse error: {e}")
                        return MCPResponse(
                            success=False,
                            error=f"JSON parse error: {e}",
                            session_id=self.session_id
                        )
                else:
                    self._record_failure(f"HTTP {status}: {text[:200]}")
                    return MCPResponse(
                        success=False,
                        error=f"HTTP {status}: {text[:200]}",
                        session_id=self.session_id
                    )

        except urllib.error.HTTPError as e:
            error_msg = f"HTTP Error {e.code}: {e.read().decode('utf-8')[:200]}"
            self._record_failure(error_msg)
            return MCPResponse(success=False, error=error_msg)

        except urllib.error.URLError as e:
            error_msg = f"Connection error: {e}"
            self._record_failure(error_msg)
            return MCPResponse(success=False, error=error_msg)
        
        except TimeoutError as e:
            error_msg = f"Request timeout after {self.timeout}s: {e}"
            self._record_failure(error_msg)
            return MCPResponse(success=False, error=error_msg)

        except Exception as e:
            error_msg = f"Unexpected error: {e}"
            self._record_failure(error_msg)
            return MCPResponse(success=False, error=error_msg)


# ── Convenience Functions ──────────────────────────────────────────────────

# Global client instance (lazy initialization)
_client: Optional[GateMCPClient] = None
_client_lock = threading.Lock()


def get_client() -> GateMCPClient:
    """Get or create the global MCP client instance."""
    global _client
    if _client is None:
        with _client_lock:
            if _client is None:
                _client = GateMCPClient()
    return _client


def initialize_client() -> MCPResponse:
    """Initialize the global MCP client."""
    client = get_client()
    return client.initialize()


def is_mcp_available() -> bool:
    """Check if MCP server is available."""
    client = get_client()
    if not client.is_connected():
        try:
            response = client.initialize()
            return response.success
        except Exception:
            return False
    return True


def get_mcp_stats() -> dict:
    """Get MCP client statistics."""
    client = get_client()
    return client.get_stats()
