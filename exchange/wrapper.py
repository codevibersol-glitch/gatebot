"""
gatebot/exchange/wrapper.py
Production-ready Gate.io integration via CCXT + MCP.
Thread-safe, retry-enabled, with proper testnet support.
MCP integration for enhanced data fetching.
"""

import math
import threading
import time
import logging
from typing import Optional, Dict, Any

import pandas as pd

try:
    import ccxt
    CCXT_AVAILABLE = True
except ImportError:
    CCXT_AVAILABLE = False

try:
    import gate_api
    GATE_API_AVAILABLE = True
except ImportError:
    GATE_API_AVAILABLE = False

# MCP integration (optional)
try:
    from gatebot.mcp import get_adapter, is_mcp_available
    MCP_AVAILABLE = True
except ImportError:
    MCP_AVAILABLE = False
    logger = logging.getLogger("gatebot.exchange")
    logger.warning("MCP module not available - install gatebot.mcp for MCP support")

logger = logging.getLogger("gatebot.exchange")


class ExchangeWrapper:
    """
    Gate.io exchange wrapper with:
    - Proper testnet URL configuration
    - Rate limit handling with exponential backoff + jitter
    - Minimum order size validation
    - Futures leverage management
    - Stop-loss/take-profit order support
    """
    
    _MAX_RETRIES = 5
    _RETRY_BASE = 0.5  # Start with 500ms
    _RATE_LIMIT_BUFFER = 0.9  # Use 90% of rate limit

    def __init__(self, use_mcp: bool = False) -> None:
        self.exchange: Optional[object] = None
        self.is_connected: bool = False
        self.is_testnet: bool = False
        self.product_type: str = "futures_usdt"  # FUTURES ONLY
        self._api_key: str = ""
        self._api_secret: str = ""
        self._lock = threading.Lock()
        self._markets: list = []
        self._market_info: Dict[str, Any] = {}  # Cache market info
        self._last_request_time: float = 0
        self._request_count: int = 0
        
        # MCP integration
        self.use_mcp = use_mcp and MCP_AVAILABLE
        self.mcp_adapter = get_adapter() if self.use_mcp else None
        self._mcp_initialized = False

        # Native gate-api SDK for futures operations (set after connect)
        self._futures_api: Optional[Any] = None

    # ---- Connection --------------------------------------------------

    def connect(self, api_key: str, api_secret: str, testnet: bool, product_type: str = "futures_usdt") -> tuple:
        if not CCXT_AVAILABLE:
            return False, "ccxt not installed. Run: pip install ccxt"
        try:
            self._api_key = api_key
            self._api_secret = api_secret
            self.is_testnet = testnet
            self.product_type = product_type

            # Configure exchange for FUTURES ONLY
            options = {
                "defaultType": "futures_usdt",
                "unifiedAccount": True,  # Required for futures API access
            }

            # Build config
            config = {
                "apiKey": api_key,
                "secret": api_secret,
                "enableRateLimit": True,
                "options": options,
                "timeout": 30000,
            }

            # CRITICAL: Set testnet URLs BEFORE creating exchange
            if testnet:
                config["urls"] = self._get_testnet_urls(product_type)

            self.exchange = ccxt.gateio(config)

            # Load markets (CRITICAL: Skip for testnet to avoid internal errors)
            # We'll use a minimal market list instead
            if testnet:
                # Testnet: Use minimal hardcoded markets
                logger.info("Testnet mode: Using minimal market list")
                self.exchange.symbols = [
                    "BTC/USDT", "ETH/USDT", "BNB/USDT", "SOL/USDT", "XRP/USDT",
                    "ADA/USDT", "DOGE/USDT", "AVAX/USDT", "MATIC/USDT", "DOT/USDT",
                ]
                self._markets = self.exchange.symbols
            else:
                # Live: Load full market list
                try:
                    self.exchange.load_markets()
                    self._markets = list(self.exchange.symbols)
                except Exception as market_error:
                    logger.error(f"Market load failed: {market_error}")
                    raise

            # Cache market info for validation
            try:
                self._cache_market_info()
            except Exception as cache_error:
                logger.warning(f"Market info cache failed: {cache_error}")
                logger.warning("Continuing without market cache")
            
            # Filter markets by product type
            try:
                if product_type == "spot":
                    self._markets = sorted(
                        [s for s in self.exchange.symbols
                         if "/USDT" in s and ":" not in s and "/USDC" not in s]
                    )
                elif product_type == "futures_usdt":
                    self._markets = sorted(
                        [s for s in self.exchange.symbols
                         if "/USDT:USDT" in s or (s.endswith("/USDT") and ":" in s)]
                    )
                else:  # futures_dlt
                    self._markets = sorted(
                        [s for s in self.exchange.symbols
                         if "/USD" in s and ":" in s]
                    )
            except Exception as filter_error:
                logger.warning(f"Market filtering failed: {filter_error}")
                self._markets = []  # Empty but functional

            # Validate credentials with balance check
            # Note: Testnet sometimes returns internal errors - we'll be lenient
            try:
                self.exchange.fetch_balance()
            except Exception as balance_error:
                balance_msg = str(balance_error)
                if "Internal error" in balance_msg or "INTERNAL" in balance_msg:
                    # Testnet server issue - still allow connection
                    logger.warning(f"Testnet balance fetch failed (server issue): {balance_error}")
                    logger.warning("Continuing anyway - you can check balance after connection")
                else:
                    # Real error - re-raise
                    raise

            self.is_connected = True
            mode = "Testnet" if testnet else "Live"
            logger.info(f"✓ Connected to Gate.io [{mode}, {product_type}] — {len(self._markets)} pairs")

            # Initialize gate-api SDK for futures operations (works with unified accounts)
            if GATE_API_AVAILABLE and not testnet:
                try:
                    # gate-api SDK v2+ format with proper authentication
                    gc = gate_api.Configuration()
                    gc.host = "https://api.gateio.ws/api/v4"
                    gc.api_key["apiv4id"] = api_key
                    gc.api_key["apiv4secret"] = api_secret
                    
                    # Create FuturesApi instance
                    self._futures_api = gate_api.FuturesApi(gate_api.ApiClient(gc))
                    logger.info("✓ gate-api FuturesApi SDK initialized (unified account support)")
                    
                    # Test the connection
                    try:
                        contracts = self._futures_api.list_futures_contracts(settle="usdt", limit=1)
                        logger.debug(f"gate-api SDK test successful - got {len(contracts) if contracts else 0} contracts")
                    except Exception as test_err:
                        logger.warning(f"gate-api SDK test failed: {test_err}")
                        self._futures_api = None
                        
                except Exception as e:
                    logger.warning(f"gate-api SDK init failed: {e}")
                    self._futures_api = None
            else:
                self._futures_api = None

            # Initialize MCP after successful CCXT connection
            if self.use_mcp and not self._mcp_initialized:
                self._init_mcp()

            return True, f"Connected [{mode}, {product_type}] — {len(self._markets)} pairs"
            
        except ccxt.AuthenticationError as e:
            self._reset()
            logger.error(f"Authentication failed: {e}")
            error_msg = str(e)
            return False, f"Invalid API credentials: {error_msg}"
        except ccxt.NetworkError as e:
            self._reset()
            logger.error(f"Network error: {e}")
            error_msg = str(e)
            return False, f"Network error: {error_msg}"
        except Exception as e:
            self._reset()
            logger.error(f"Connection failed: {e}")
            error_msg = str(e)
            return False, f"Connection failed: {error_msg}"

    def _get_testnet_urls(self, product_type: str) -> dict:
        """
        Get proper testnet URLs for Gate.io.
        Gate.io uses separate testnet endpoints.
        
        CCXT expects urls['api']['public'] and urls['api']['private'] to be dicts
        with keys like 'spot', 'margin', 'futures', etc.
        
        Returns the full urls dict that CCXT expects.
        
        NOTE: Gate.io testnet URLs as of 2024:
        - Spot: https://api-testnet.gateapi.io/api/v4
        - Futures: https://fx-api-testnet.gateio.ws/api/v4
        """
        # Base testnet URL - using gateapi.io which is the current testnet domain
        if product_type == "spot":
            testnet_url = "https://api-testnet.gateapi.io/api/v4"
        else:  # futures
            testnet_url = "https://fx-api-testnet.gateio.ws/api/v4"
        
        # Build the nested structure CCXT expects
        return {
            "api": {
                "public": {
                    "spot": testnet_url,
                    "margin": testnet_url,
                    "wallet": testnet_url,
                    "futures": testnet_url,
                    "delivery": testnet_url,
                    "options": testnet_url,
                    "sub_accounts": testnet_url,
                    "earn": testnet_url,
                },
                "private": {
                    "spot": testnet_url,
                    "margin": testnet_url,
                    "wallet": testnet_url,
                    "futures": testnet_url,
                    "delivery": testnet_url,
                    "options": testnet_url,
                    "subAccounts": testnet_url,
                    "unified": testnet_url,
                    "rebate": testnet_url,
                    "earn": testnet_url,
                    "account": testnet_url,
                    "loan": testnet_url,
                }
            }
        }

    def _cache_market_info(self) -> None:
        """Cache market info for minimum order validation."""
        try:
            for symbol in self.exchange.symbols:
                market = self.exchange.market(symbol)
                self._market_info[symbol] = {
                    "min_cost": market.get("limits", {}).get("cost", {}).get("min") or 0,
                    "min_amount": market.get("limits", {}).get("amount", {}).get("min") or 0,
                    "min_price": market.get("limits", {}).get("price", {}).get("min") or 0,
                    "contract_size": market.get("contractSize") or 1.0,
                    "precision_amount": market.get("precision", {}).get("amount", 8),
                    "precision_price": market.get("precision", {}).get("price", 8),
                    "type": market.get("type", "spot"),
                    "contract": market.get("contract", False),
                }
        except Exception as e:
            logger.error(f"Error caching market info: {e}")

    def _init_mcp(self) -> None:
        """Initialize MCP adapter for data fetching."""
        if not self.use_mcp or self._mcp_initialized:
            return
        
        try:
            if self.mcp_adapter.initialize():
                self._mcp_initialized = True
                logger.info("✓ MCP Adapter initialized successfully")
            else:
                logger.warning("MCP Adapter initialization failed - falling back to CCXT only")
                self.use_mcp = False
        except Exception as e:
            logger.warning(f"MCP init error: {e} - using CCXT only")
            self.use_mcp = False

    def get_mcp_stats(self) -> Optional[dict]:
        """Get MCP statistics if available."""
        if self.use_mcp and self.mcp_adapter:
            return self.mcp_adapter.get_stats()
        return None
    
    def disable_mcp(self) -> None:
        """Permanently disable MCP and use CCXT only."""
        if self.use_mcp and self.mcp_adapter:
            self.mcp_adapter.client.disable()
            self.use_mcp = False
            logger.warning("MCP disabled - using CCXT only")
    
    def _fetch_with_timeout(self, func, *args, timeout: float = 3.0, default=None):
        """
        Execute a function with timeout using a worker thread.
        Prevents MCP calls from blocking the trading loop.
        """
        import queue
        
        result_queue = queue.Queue()
        
        def worker():
            try:
                result = func(*args)
                result_queue.put(('success', result))
            except Exception as e:
                result_queue.put(('error', e))
        
        thread = threading.Thread(target=worker, daemon=True)
        thread.start()
        
        try:
            status, result = result_queue.get(timeout=timeout)
            if status == 'error':
                raise result
            return result
        except queue.Empty:
            logger.warning(f"MCP call timed out after {timeout}s - using fallback")
            return default
        except Exception as e:
            logger.debug(f"MCP call failed: {e} - using fallback")
            return default

    def disconnect(self) -> None:
        self._reset()
        logger.info("Disconnected")

    def _reset(self) -> None:
        self._api_key = self._api_secret = ""
        self.exchange = None
        self.is_connected = False
        self._markets = []
        self._market_info = {}

    # ---- Rate Limiting & Retry ---------------------------------------

    def _with_retry(self, fn, *args, **kwargs):
        """
        Execute function with exponential backoff, jitter, and rate limit handling.
        """
        import random
        
        for attempt in range(self._MAX_RETRIES):
            try:
                # Rate limit check
                self._wait_for_rate_limit()
                
                result = fn(*args, **kwargs)
                self._request_count += 1
                return result
                
            except ccxt.AuthenticationError:
                logger.error("Authentication error - check API keys")
                raise
            except ccxt.RateLimitExceeded as e:
                wait_time = self._RETRY_BASE * (2 ** attempt) * (1 + random.random() * 0.5)
                logger.warning(f"Rate limited. Waiting {wait_time:.2f}s...")
                time.sleep(wait_time)
            except (ccxt.NetworkError, ccxt.RequestTimeout) as e:
                if attempt == self._MAX_RETRIES - 1:
                    logger.error(f"Network error after {attempt + 1} attempts: {e}")
                    raise
                wait_time = self._RETRY_BASE * (2 ** attempt) * (1 + random.random() * 0.5)
                logger.warning(f"Network error, retrying in {wait_time:.2f}s...")
                time.sleep(wait_time)
            except Exception as e:
                logger.error(f"Unexpected error: {e}")
                raise
        
        raise Exception(f"Failed after {self._MAX_RETRIES} attempts")

    def _wait_for_rate_limit(self) -> None:
        """Enforce rate limiting with buffer."""
        if self.exchange and hasattr(self.exchange, 'rateLimit'):
            rate_limit = self.exchange.rateLimit / 1000.0  # Convert to seconds
            elapsed = time.time() - self._last_request_time
            if elapsed < rate_limit * self._RATE_LIMIT_BUFFER:
                time.sleep((rate_limit * self._RATE_LIMIT_BUFFER) - elapsed)
        self._last_request_time = time.time()

    # ---- Data fetching -----------------------------------------------

    def fetch_balance(self) -> dict:
        """
        Fetch account balance.
        Returns dict with currency keys and balance info.
        For unified accounts, tries multiple methods.
        """
        if not self.is_connected:
            return {}
        try:
            # Method 1: Try with unified account type
            try:
                logger.debug("[DEBUG] Trying fetch_balance with type=unified...")
                raw = self.exchange.fetch_balance(params={"type": "unified"})
                if raw:
                    logger.debug(f"[DEBUG] Unified balance returned {len(raw)} items")
            except Exception as e:
                logger.debug(f"Unified balance failed: {e}")
                # Method 2: Standard balance
                logger.debug("[DEBUG] Trying standard fetch_balance...")
                raw = self._with_retry(self.exchange.fetch_balance)
            
            result = {}
            for k, v in raw.items():
                if not isinstance(v, dict):
                    continue
                total = float(v.get("total") or 0)
                free  = float(v.get("free")  or 0)
                used  = float(v.get("used")  or 0)
                # Include if total OR free > 0 (Gate.io sometimes shows total=0 with free>0)
                if total > 0 or free > 0:
                    result[k] = {"free": free, "used": used, "total": max(total, free)}
            
            logger.debug(f"[DEBUG] Balance: {len(result)} currencies with non-zero balance")
            if result:
                logger.info(f"Wallet balance: {', '.join(list(result.keys())[:10])}{'...' if len(result) > 10 else ''}")
            return result
            
        except Exception as e:
            error_msg = str(e)
            # Handle Gate.io testnet internal errors gracefully
            if "Internal error" in error_msg or "INTERNAL" in error_msg:
                logger.warning(f"Testnet server balance error: {e}")
                return {}
            logger.error(f"fetch_balance: {e}")
            return {}

    def fetch_unified_balance(self) -> dict:
        """Fetch balance for unified margin account (futures)."""
        if not self.is_connected:
            return {}
        if self.product_type == "spot":
            return self.fetch_balance()
        try:
            # Gate.io unified margin
            raw = self._with_retry(
                self.exchange.fetch_balance,
                params={"type": "margin"}
            )
            return {
                k: {"free": float(v["free"] or 0), "used": float(v["used"] or 0), "total": float(v["total"] or 0)}
                for k, v in raw.items()
                if isinstance(v, dict) and v.get("total") and float(v["total"]) > 0
            }
        except Exception as e:
            logger.error(f"fetch_unified_balance: {e}")
            return self.fetch_balance()

    def fetch_ticker(self, symbol: str) -> dict:
        if not self.is_connected:
            return {}
        
        # Try MCP first if available and initialized
        if self.use_mcp and self._mcp_initialized:
            try:
                # Use timeout wrapper to prevent blocking (3 second max)
                mcp_ticker = self._fetch_with_timeout(
                    self.mcp_adapter.fetch_ticker,
                    symbol,
                    timeout=3.0,
                    default=None
                )
                if mcp_ticker:
                    logger.debug(f"MCP ticker success: {symbol}")
                    return mcp_ticker
            except Exception as mcp_error:
                logger.debug(f"MCP ticker failed for {symbol}: {mcp_error}")
        
        # Fallback to CCXT
        try:
            return self._with_retry(self.exchange.fetch_ticker, symbol)
        except Exception as e:
            error_msg = str(e)
            # Handle Gate.io testnet internal errors gracefully
            if "Internal error" in error_msg or "INTERNAL" in error_msg:
                logger.warning(f"Testnet server ticker error for {symbol}: {e}")
                return {}
            logger.error(f"fetch_ticker({symbol}): {e}")
            return {}

    def fetch_tickers(self, symbols: list) -> dict:
        if not self.is_connected:
            return {}
        try:
            return self._with_retry(self.exchange.fetch_tickers, symbols)
        except Exception:
            result = {}
            for s in symbols:
                try:
                    result[s] = self.fetch_ticker(s)
                except Exception:
                    pass
            return result

    def fetch_ohlcv(self, symbol: str, timeframe: str = "1h",
                    limit: int = 200) -> pd.DataFrame:
        if not self.is_connected:
            return pd.DataFrame()
        
        # Try MCP first if available and initialized
        if self.use_mcp and self._mcp_initialized:
            try:
                # Use timeout wrapper to prevent blocking (3 second max)
                mcp_df = self._fetch_with_timeout(
                    self.mcp_adapter.fetch_ohlcv,
                    symbol, timeframe, limit,
                    timeout=3.0,
                    default=pd.DataFrame()
                )
                if mcp_df is not None and not mcp_df.empty:
                    logger.debug(f"MCP OHLCV success: {symbol} ({len(mcp_df)} candles)")
                    return mcp_df
            except Exception as mcp_error:
                logger.debug(f"MCP OHLCV failed for {symbol}: {mcp_error}")
        
        # Fallback to CCXT
        try:
            raw = self._with_retry(self.exchange.fetch_ohlcv, symbol, timeframe, limit=limit)
            if not raw or len(raw) == 0:
                return pd.DataFrame()

            df = pd.DataFrame(raw, columns=["ts", "open", "high", "low", "close", "volume"])
            df["ts"] = pd.to_datetime(df["ts"], unit="ms")
            df.set_index("ts", inplace=True)
            df = df.astype(float)
            
            # Validate data quality
            if self._validate_ohlcv(df):
                return df
            else:
                logger.warning(f"OHLCV validation failed for {symbol}")
                return pd.DataFrame()
                
        except Exception as e:
            error_msg = str(e)
            # Handle Gate.io testnet internal errors gracefully
            if "Internal error" in error_msg or "INTERNAL" in error_msg:
                logger.warning(f"Testnet server error for {symbol}: {e}")
                return pd.DataFrame()
            logger.error(f"fetch_ohlcv({symbol}): {e}")
            return pd.DataFrame()

    def _validate_ohlcv(self, df: pd.DataFrame) -> bool:
        """Validate OHLCV data quality."""
        if df.empty or len(df) < 10:
            return False

        # Require at least some volume in the last 40 bars (~3h on 5m).
        # Last-5-bar check was too strict for futures where individual
        # bars can be quiet even on active contracts.
        if df["volume"].iloc[-40:].sum() == 0:
            return False

        return True

    def fetch_order_book(self, symbol: str, limit: int = 10) -> dict:
        if not self.is_connected:
            return {"bids": [], "asks": []}
        
        # Try MCP first if available and initialized
        if self.use_mcp and self._mcp_initialized:
            try:
                # Use timeout wrapper to prevent blocking (3 second max)
                mcp_ob = self._fetch_with_timeout(
                    self.mcp_adapter.fetch_order_book,
                    symbol, limit,
                    timeout=3.0,
                    default={"bids": [], "asks": []}
                )
                if mcp_ob and (mcp_ob.get("bids") or mcp_ob.get("asks")):
                    logger.debug(f"MCP orderbook success: {symbol}")
                    return mcp_ob
            except Exception as mcp_error:
                logger.debug(f"MCP orderbook failed for {symbol}: {mcp_error}")
        
        # Fallback to CCXT
        try:
            ob = self._with_retry(self.exchange.fetch_order_book, symbol, limit)
            return {"bids": ob.get("bids", [])[:limit], "asks": ob.get("asks", [])[:limit]}
        except Exception as e:
            logger.error(f"fetch_order_book: {e}")
            return {"bids": [], "asks": []}

    def fetch_open_orders(self, symbol=None) -> list:
        if not self.is_connected:
            return []
        try:
            return self._with_retry(self.exchange.fetch_open_orders, symbol) or []
        except Exception as e:
            logger.error(f"fetch_open_orders: {e}")
            return []

    def fetch_order_history(self, symbol=None, limit: int = 50) -> list:
        if not self.is_connected:
            return []
        try:
            orders = self._with_retry(self.exchange.fetch_orders, symbol, limit=limit) or []
            return [o for o in orders if o.get("status") in ("closed", "canceled")]
        except Exception as e:
            logger.error(f"fetch_order_history: {e}")
            return []

    def fetch_my_trades(self, symbol=None, limit: int = 50) -> list:
        if not self.is_connected:
            return []
        try:
            # For spot: use CCXT's fetch_my_trades
            if self.product_type == "spot":
                return self._with_retry(self.exchange.fetch_my_trades, symbol, limit=limit) or []
            else:
                # For futures: would need different endpoint
                logger.warning(f"fetch_my_trades not supported for {self.product_type}")
                return []
        except Exception as e:
            logger.error(f"fetch_my_trades: {e}")
            return []
    
    def fetch_spot_trades(self, symbol: str, limit: int = 50) -> list:
        """
        Fetch spot trade history directly from Gate.io API.
        Uses CCXT's privateSpotGetMyTrades method.
        """
        if not self.is_connected or self.product_type != "spot":
            return []
        
        try:
            # Convert symbol format: BTC3L/USDT → BTC3L_USDT
            currency_pair = symbol.replace("/", "_")
            
            # Use CCXT's Gate.io specific method
            raw_trades = self._with_retry(
                self.exchange.privateSpotGetMyTrades,
                params={
                    "currency_pair": currency_pair,
                    "limit": str(limit),
                }
            )
            
            if raw_trades:
                logger.debug(f"Fetched {len(raw_trades)} raw trades for {symbol}")
                # Log first trade for debugging
                if raw_trades:
                    logger.info(f"[DEBUG] {symbol} First raw trade: {raw_trades[0]}")
                
                # Convert to CCXT format
                result = []
                for trade in raw_trades:
                    try:
                        price = float(trade.get("price", 0) or 0)
                        amount = float(trade.get("amount", 0) or 0)
                        cost = price * amount
                        
                        result.append({
                            "symbol": symbol,
                            "side": trade.get("side", "buy"),
                            "price": price,
                            "amount": amount,
                            "cost": cost,
                            "timestamp": int(float(trade.get("create_time", 0) or 0)) * 1000,
                            "id": str(trade.get("id", "")),
                            "order_id": str(trade.get("order_id", "")),
                            "fee_currency": trade.get("currency", "USDT"),
                            "fee_amount": float(trade.get("fee", 0) or 0),
                        })
                    except (ValueError, TypeError) as parse_err:
                        logger.warning(f"[DEBUG] {symbol} Failed to parse trade: {parse_err}, trade={trade}")
                        continue
                
                logger.debug(f"Converted {len(result)} trades for {symbol}")
                return result
            return []
            
        except Exception as e:
            logger.error(f"fetch_spot_trades: {e}")
            import traceback
            logger.error(f"fetch_spot_traces traceback: {traceback.format_exc()}")
            return []

    def fetch_positions(self, params: dict = None) -> list:
        """
        Fetch all open positions from Gate.io futures.
        Tries multiple methods to get positions.
        """
        if not self.is_connected:
            return []
        
        # Method 1: Try CCXT with explicit futures type
        try:
            # Ensure exchange is in futures mode
            original_type = self.exchange.options.get("defaultType", "spot")
            self.exchange.options["defaultType"] = "futures_usdt"
            
            # Fetch positions
            positions = self.exchange.fetch_positions()
            
            # Restore original
            self.exchange.options["defaultType"] = original_type
            
            if positions is not None and len(positions) > 0:
                result = []
                for p in positions:
                    size = float(p.get("contracts") or 0)
                    if size == 0:
                        continue
                    result.append({
                        "contract":       p.get("symbol", "").replace("/", "_"),
                        "size":           size,
                        "entry_price":    str(p.get("entryPrice") or "0"),
                        "unrealised_pnl": str(p.get("unrealizedPnl") or "0"),
                        "leverage":       str(p.get("leverage") or "1"),
                    })
                logger.info(f"Fetched {len(result)} futures positions via CCXT")
                return result
        except Exception as e:
            logger.debug(f"CCXT method 1 failed: {e}")
        
        # Method 2: Try CCXT without type switch
        try:
            positions = self.exchange.fetch_positions()
            if positions is not None and len(positions) > 0:
                result = []
                for p in positions:
                    size = float(p.get("contracts") or 0)
                    if size == 0:
                        continue
                    result.append({
                        "contract":       p.get("symbol", "").replace("/", "_"),
                        "size":           size,
                        "entry_price":    str(p.get("entryPrice") or "0"),
                        "unrealised_pnl": str(p.get("unrealizedPnl") or "0"),
                        "leverage":       str(p.get("leverage") or "1"),
                    })
                logger.info(f"Fetched {len(result)} futures positions via CCXT (no switch)")
                return result
        except Exception as e:
            logger.debug(f"CCXT method 2 failed: {e}")
        
        # Method 3: Try direct HTTP request to Gate.io API
        try:
            import requests
            import time
            import hashlib
            import hmac
            
            # Gate.io API v4 endpoint
            url = "https://api.gateio.ws/api/v4/futures/usdt/positions"
            
            # Generate timestamp and signature
            timestamp = str(int(time.time()))
            message = f"GET\n{url}\n\n{timestamp}"
            signature = hmac.new(
                self._api_secret.encode('utf-8'),
                message.encode('utf-8'),
                hashlib.sha512
            ).hexdigest()
            
            headers = {
                "KEY": self._api_key,
                "Timestamp": timestamp,
                "SIGN": signature
            }
            
            response = requests.get(url, headers=headers, timeout=10)
            
            if response.status_code == 200:
                raw = response.json()
                logger.info(f"Direct API returned {len(raw)} positions")
                
                result = []
                for p in raw:
                    size = float(p.get("size") or 0)
                    if size == 0:
                        continue
                    result.append({
                        "contract":       p.get("contract", "").replace("_", "/"),
                        "size":           size,
                        "entry_price":    str(p.get("entry_price") or "0"),
                        "unrealised_pnl": str(p.get("unrealised_pnl") or "0"),
                        "leverage":       str(p.get("leverage") or "1"),
                    })
                
                if result:
                    logger.info(f"Fetched {len(result)} futures positions via direct HTTP API")
                return result
            else:
                logger.debug(f"Direct API failed: {response.status_code} - {response.text}")
        except Exception as e:
            logger.debug(f"Direct HTTP method failed: {e}")
        
        # All methods failed - return empty (don't spam logs)
        return []
    
    def verify_spot_position(self, symbol: str, expected_qty: float, expected_entry: float) -> dict:
        """
        Verify a spot position against the exchange balance.
        
        Returns dict with:
        - matches: bool (whether position matches)
        - actual_qty: float (actual balance)
        - current_price: float (current market price)
        - current_value: float (current value in USD)
        - difference: float (qty difference)
        """
        if not self.is_connected:
            return {"error": "Not connected"}
        
        try:
            # Get balance
            balance = self.fetch_balance()
            base_currency = symbol.split("/")[0]
            base_info = balance.get(base_currency, {})
            actual_qty = float(base_info.get("total", 0) or 0)
            
            # Get current price
            ticker = self.fetch_ticker(symbol)
            current_price = ticker.get('last', 0) if ticker else 0
            current_value = actual_qty * current_price
            
            # Compare
            qty_diff = actual_qty - expected_qty
            matches = abs(qty_diff) < (expected_qty * 0.01)  # Within 1%
            
            result = {
                "symbol": symbol,
                "matches": matches,
                "expected_qty": expected_qty,
                "actual_qty": actual_qty,
                "expected_entry": expected_entry,
                "current_price": current_price,
                "current_value": current_value,
                "difference": qty_diff,
                "difference_pct": (qty_diff / expected_qty * 100) if expected_qty > 0 else 0,
            }
            
            if not matches:
                logger.warning(
                    f"Position mismatch for {symbol}: "
                    f"expected={expected_qty}, actual={actual_qty}, "
                    f"diff={qty_diff:.4f} ({result['difference_pct']:.2f}%)"
                )
            else:
                logger.debug(f"Position verified for {symbol}: {actual_qty} @ ${current_price:.4f}")
            
            return result
            
        except Exception as e:
            logger.error(f"verify_spot_position error: {e}")
            return {"error": str(e)}
    
    def get_average_cost(self, symbol: str) -> dict:
        """
        Calculate the actual average cost basis for CURRENT holdings.
        Uses FIFO method: matches buys with sells to find remaining cost basis.
        """
        if not self.is_connected:
            return {"error": "Not connected"}
        
        try:
            # For spot tokens, use direct Gate.io API
            if self.product_type == "spot":
                trades = self.fetch_spot_trades(symbol, limit=100)
            else:
                # For futures, use gate-api SDK or CCXT
                trades = self.fetch_my_trades(symbol, limit=100)
            
            if not trades:
                # No trade history - use current price as fallback
                ticker = self.fetch_ticker(symbol)
                current_price = float(ticker.get("last") or 0)
                if current_price:
                    return {
                        "average_cost": current_price,
                        "total_cost": 0,
                        "trade_count": 0,
                        "note": "No trade history - using current price"
                    }
                return {"error": "No trade history found"}
            
            # Calculate cost basis using FIFO method
            # Track inventory: list of (qty, cost_per_unit) for remaining buys
            inventory = []  # Remaining buy lots: [(qty, price), ...]
            total_spent = 0.0  # Total spent on remaining position
            
            for trade in sorted(trades, key=lambda t: t.get('timestamp', 0)):
                side = trade.get('side', '').lower()
                qty = float(trade.get('amount', 0) or 0)
                price = float(trade.get('price', 0) or 0)
                
                if qty <= 0 or price <= 0:
                    continue
                
                if side == 'buy':
                    # Add to inventory
                    inventory.append([qty, price])  # [qty, price] (mutable)
                    total_spent += qty * price
                    logger.debug(f"[DEBUG] {symbol} BUY: +{qty} @ ${price} (total spent: ${total_spent:.4f})")
                    
                elif side == 'sell':
                    # Remove from inventory (FIFO)
                    remaining_to_sell = qty
                    while remaining_to_sell > 0 and inventory:
                        oldest_lot = inventory[0]
                        if oldest_lot[0] <= remaining_to_sell:
                            # Use up entire lot
                            total_spent -= oldest_lot[0] * oldest_lot[1]
                            remaining_to_sell -= oldest_lot[0]
                            inventory.pop(0)
                            logger.debug(f"[DEBUG] {symbol} SELL: -{oldest_lot[0]} from lot @ ${oldest_lot[1]}")
                        else:
                            # Partially use lot
                            used = remaining_to_sell
                            total_spent -= used * oldest_lot[1]
                            oldest_lot[0] -= used
                            remaining_to_sell = 0
                            logger.debug(f"[DEBUG] {symbol} SELL: -{used} from lot @ ${oldest_lot[1]}")
            
            # Calculate average cost for remaining position
            remaining_qty = sum(lot[0] for lot in inventory)
            
            if remaining_qty > 0 and total_spent > 0:
                average_cost = total_spent / remaining_qty
                
                logger.info(
                    f"[DEBUG] {symbol}: ✅ AVG COST = ${average_cost:.4f} | "
                    f"Remaining Qty={remaining_qty:.4f} | Cost Basis=${total_spent:.2f} | "
                    f"Inventory lots={len(inventory)}"
                )
                
                return {
                    "symbol": symbol,
                    "average_cost": average_cost,
                    "total_qty": remaining_qty,
                    "total_cost": total_spent,
                    "trade_count": len(inventory),
                }
            else:
                logger.warning(f"[DEBUG] {symbol} - No remaining position from trade history")
                return {"error": "No remaining position"}
                
        except Exception as e:
            logger.error(f"[DEBUG] {symbol} - get_average_cost error: {e}")
            import traceback
            logger.error(f"[DEBUG] Traceback: {traceback.format_exc()}")
            return {"error": str(e)}
    
    def fetch_position_pnl(self, symbol: str) -> dict:
        """
        Fetch PnL data for a specific position.
        Returns: {unrealised_pnl, realised_pnl, entry_price, mark_price, size, etc.}
        """
        if not self.is_connected:
            return {}
        
        try:
            # Convert symbol format (BTC/USDT -> BTC_USDT)
            contract = symbol.replace('/', '_').replace('USDT', 'USDT')
            
            position = self._with_retry(
                self.exchange.futures_private_apiV4,
                "GET",
                f"/futures/usdt/positions/{contract}"
            )
            
            if position:
                logger.debug(f"Fetched PnL for {symbol}: unrealised={position.get('unrealised_pnl')}")
                return position
            return {}
        except Exception as e:
            logger.debug(f"fetch_position_pnl: {e}")
            return {}
    
    def fetch_account_pnl(self) -> dict:
        """
        Fetch account-wide PnL data.
        Returns: {unrealized_pnl, realized_pnl, total_balance, available, etc.}
        """
        if not self.is_connected:
            return {}
        try:
            account = self._with_retry(
                self.exchange.futures_private_apiV4,
                "GET",
                "/futures/usdt/accounts"
            )
            
            if account:
                return {
                    'unrealized_pnl': float(account.get('unrealized_pnl', 0)),
                    'realized_pnl': float(account.get('realized_pnl', 0)),
                    'total_balance': float(account.get('total', 0)),
                    'available': float(account.get('available', 0)),
                    'position_margin': float(account.get('position_margin', 0)),
                }
            return {}
        except Exception as e:
            logger.error(f"fetch_account_pnl: {e}")
            return {}
    
    def fetch_my_trades(self, symbol: str, limit: int = 50) -> list:
        """Fetch personal trading history with PnL for each trade."""
        if not self.is_connected:
            return []
        
        # Method 1: Try gate-api SDK directly (works for unified accounts)
        if self._futures_api:
            try:
                contract = self._ccxt_to_contract(symbol)
                trades = self._futures_api.list_my_trades(
                    settle="usdt",
                    contract=contract,
                    limit=limit
                )
                if trades:
                    logger.info(f"Fetched {len(trades)} trades for {symbol} via gate-api")
                    return list(trades)
            except Exception as e:
                logger.debug(f"gate-api fetch_my_trades failed: {e}")
        
        # Method 2: Try CCXT unified API
        try:
            # CCXT unified futures API
            trades = self.exchange.fetch_my_trades(symbol, limit=limit)
            if trades:
                logger.info(f"Fetched {len(trades)} trades for {symbol} via CCXT")
                return trades
        except Exception as e:
            logger.debug(f"CCXT fetch_my_trades failed: {e}")
        
        # No trades found (not an error - user may not have trades)
        return []

    # ---- Leverage Management (Futures) -------------------------------

    def _ccxt_to_contract(self, symbol: str) -> str:
        """Convert CCXT symbol 'ACE/USDT:USDT' → Gate.io contract 'ACE_USDT'."""
        base = symbol.split("/")[0]
        quote = symbol.split("/")[1].split(":")[0]
        return f"{base}_{quote}"

    def set_leverage(self, symbol: str, leverage: int, _margin_mode: str = "cross") -> bool:
        """Set leverage for a futures position using gate-api SDK."""
        if not self.is_connected:
            return False
        if ":USDT" not in symbol and ":USD" not in symbol:
            return False  # spot has no leverage

        with self._lock:
            try:
                contract = self._ccxt_to_contract(symbol)
                
                # Use gate-api SDK (works for unified accounts)
                if self._futures_api:
                    # For unified accounts, use update_position_leverage endpoint
                    self._futures_api.update_position_leverage(
                        settle="usdt",
                        contract=contract,
                        leverage=str(leverage)
                    )
                    logger.info(f"✓ Set {leverage}x leverage for {contract} via gate-api")
                    return True
                else:
                    # Fallback to CCXT unified API
                    self.exchange.set_leverage(leverage, symbol)
                    logger.info(f"✓ Set {leverage}x leverage for {symbol} via CCXT")
                    return True
                    
            except Exception as e:
                logger.error(f"set_leverage failed: {e}")
                # Fallback: Try direct HTTP request
                try:
                    import requests
                    import time
                    import hashlib
                    import hmac
                    
                    contract = self._ccxt_to_contract(symbol)
                    url = f"https://api.gateio.ws/api/v4/futures/usdt/positions/{contract}/leverage"
                    
                    timestamp = str(int(time.time()))
                    message = f"PUT\n{url}\n\n{timestamp}\nleverage={leverage}"
                    signature = hmac.new(
                        self._api_secret.encode('utf-8'),
                        message.encode('utf-8'),
                        hashlib.sha512
                    ).hexdigest()
                    
                    headers = {
                        "KEY": self._api_key,
                        "Timestamp": timestamp,
                        "SIGN": signature,
                        "Content-Type": "application/json"
                    }
                    
                    response = requests.put(
                        url,
                        headers=headers,
                        json={"leverage": str(leverage)},
                        timeout=10
                    )
                    
                    if response.status_code == 200:
                        logger.info(f"✓ Set {leverage}x leverage for {contract} via direct HTTP")
                        return True
                    else:
                        logger.error(f"set_leverage HTTP failed: {response.status_code} - {response.text}")
                        return False
                        
                except Exception as http_err:
                    logger.error(f"set_leverage HTTP fallback failed: {http_err}")
                    return False

    def get_max_leverage(self, symbol: str) -> int:
        """Get maximum allowed leverage for symbol."""
        if not self.is_connected:
            return 1
        try:
            market = self.exchange.market(symbol)
            return market.get("limits", {}).get("leverage", {}).get("max", 20)
        except Exception:
            return 20

    # ---- Order Management -------------------------------------------

    def get_market_info(self, symbol: str) -> dict:
        """Get cached market info for order validation."""
        return self._market_info.get(symbol, {
            "min_cost": 1.0,
            "min_amount": 0.0,
            "min_price": 0.0,
            "precision_amount": 8,
            "precision_price": 8,
        })

    def validate_order(self, symbol: str, side: str, amount: float, price: float = None) -> tuple:
        """
        Validate order parameters against exchange limits.

        Returns:
            (is_valid, error_message, adjusted_amount, adjusted_price)
        """
        info = self.get_market_info(symbol)

        if not self.is_connected:
            return False, "Not connected", 0, 0

        # Get current price if not provided
        if price is None or price <= 0:
            ticker = self.fetch_ticker(symbol)
            price = ticker.get("last", 0) if ticker else 0

        if price <= 0:
            return False, "Invalid price", 0, 0

        # Check minimum cost
        notional = amount * price
        if info["min_cost"] > 0 and notional < info["min_cost"]:
            return False, f"Minimum order: ${info['min_cost']} (got ${notional:.2f})", 0, 0

        # Floor-truncate to market's amount precision.
        # Gate.io enforces per-token lot sizes (e.g. AKE allows max 2 decimal places).
        # We ALWAYS truncate DOWN so we never try to sell more than the exchange allows.
        # e.g. precision=2 → 15620.11871 becomes 15620.11 (the maximum tradeable amount)
        precision = info.get("precision_amount", 8)
        if isinstance(precision, (int, float)) and precision >= 0:
            decimals = int(precision)
            factor = 10 ** decimals
            truncated = math.floor(amount * factor) / factor
            if truncated != amount:
                logger.debug(
                    f"validate_order: floor-truncated {symbol} amount "
                    f"{amount} → {truncated} (precision={decimals}dp)"
                )
            amount = truncated

        # Re-check minimum amount after truncation
        if info["min_amount"] > 0 and amount < info["min_amount"]:
            return False, f"Minimum amount: {info['min_amount']} (got {amount})", 0, 0

        # Re-check minimum cost after truncation
        notional = amount * price
        if info["min_cost"] > 0 and notional < info["min_cost"]:
            return False, f"Minimum order: ${info['min_cost']} (got ${notional:.2f})", 0, 0

        return True, "", amount, price

    def place_order(self, symbol: str, side: str, order_type: str,
                    amount: float, price=None, params=None,
                    stop_loss_price: float = None, take_profit_price: float = None) -> Optional[dict]:
        """
        Place order with optional stop-loss and take-profit.
        
        For Gate.io market BUY orders: Requires special handling
        """
        if not self.is_connected:
            return None
        
        # Validate and round amount to exchange precision
        is_valid, error, adj_amount, adj_price = self.validate_order(symbol, side, amount, price)
        if not is_valid:
            logger.error(f"Order validation failed: {error}")
            return None
        
        with self._lock:
            try:
                order_params = params or {}
                is_futures = ":USDT" in symbol or ":USD" in symbol

                # Add reduce-only for futures closes
                if is_futures:
                    order_params["reduceOnly"] = order_params.get("reduceOnly", False)

                # Gate.io special handling for spot market orders only
                if order_type == "market" and not is_futures:
                    order_params["type"] = "market"
                    order_params["account_type"] = "spot"

                    # For market BUY on Gate.io spot: need to pass cost in params
                    if side == "buy":
                        if price is None:
                            ticker = self.fetch_ticker(symbol)
                            price = ticker.get('last', 0)
                        cost = adj_amount * price
                        order_params["cost"] = cost
                        logger.info(f"Market BUY: {symbol}, Cost: ${cost:.2f}")
                
                # Create order
                order = self._with_retry(
                    self.exchange.create_order,
                    symbol, 
                    order_type, 
                    side, 
                    adj_amount,
                    adj_price if order_type == "limit" else None,
                    order_params
                )
                
                # Place stop-loss if specified (futures only)
                if stop_loss_price and is_futures:
                    self._place_stop_order(symbol, side, stop_loss_price, "stop_loss", adj_amount)

                # Place take-profit if specified (futures only)
                if take_profit_price and is_futures:
                    self._place_stop_order(symbol, side, take_profit_price, "take_profit", adj_amount)
                
                logger.info(f"✓ ORDER {side.upper()} {adj_amount} {symbol} @ {adj_price or 'MARKET'} → id={order.get('id')}")
                return order
                
            except Exception as e:
                error_msg = str(e)
                logger.error(f"place_order: {error_msg}")
                logger.error(f"  Symbol: {symbol}, Side: {side}, Amount: {amount}, Adjusted: {adj_amount}")
                logger.error(f"  Type: {order_type}, Price: {price}, Params: {params}")
                return None

    def _place_stop_order(self, symbol: str, _side: str, trigger_price: float,
                          stop_type: str, _amount: float) -> Optional[dict]:
        """Place exchange-side SL/TP via Gate.io price-triggered futures order."""
        if not self._futures_api:
            logger.debug(f"[STOP] gate-api unavailable, skipping {stop_type} for {symbol}")
            return None
        try:
            contract = self._ccxt_to_contract(symbol)
            # rule 1 = price >= trigger (take-profit for longs)
            # rule 2 = price <= trigger (stop-loss for longs)
            rule = 1 if stop_type == "take_profit" else 2
            initial = gate_api.FuturesInitialOrder(
                contract=contract,
                size=0,        # 0 = close entire position
                price="0",     # market price
                tif="ioc",
                close=True,
                reduce_only=True,
            )
            trigger = gate_api.FuturesPriceTrigger(
                strategy_type=0,
                price_type=0,
                price=str(round(trigger_price, 8)),
                rule=rule,
                expiration=86400,
            )
            order = gate_api.FuturesPriceTriggeredOrder(initial=initial, trigger=trigger)
            resp = self._futures_api.create_price_triggered_order(
                settle="usdt",
                futures_price_triggered_order=order,
            )
            logger.info(f"✓ {stop_type.upper()} trigger placed @ {trigger_price} for {contract}")
            return {"id": str(resp.id) if resp else None}
        except Exception as e:
            logger.error(f"_place_stop_order ({stop_type}): {e}")
            return None

    def cancel_order(self, order_id: str, symbol: str) -> bool:
        if not self.is_connected:
            return False
        with self._lock:
            try:
                self._with_retry(self.exchange.cancel_order, order_id, symbol)
                return True
            except Exception as e:
                logger.error(f"cancel_order: {e}")
                return False

    def cancel_all_orders(self, symbol: str = None) -> int:
        """Cancel all open orders, optionally for a specific symbol."""
        if not self.is_connected:
            return 0
        
        try:
            open_orders = self.fetch_open_orders(symbol)
            cancelled = 0
            
            for order in open_orders:
                if self.cancel_order(order["id"], order["symbol"]):
                    cancelled += 1
            
            logger.info(f"Cancelled {cancelled} orders")
            return cancelled
            
        except Exception as e:
            logger.error(f"cancel_all_orders: {e}")
            return 0

    def get_markets(self) -> list:
        return self._markets

    def get_usdt_pairs(self) -> list:
        """Get all USDT spot trading pairs."""
        pairs = [s for s in self._markets if s.endswith("/USDT") and ":" not in s]
        logger.debug(f"get_usdt_pairs: Found {len(pairs)} spot pairs from {len(self._markets)} total markets")
        if len(pairs) == 0:
            logger.warning(f"get_usdt_pairs: No spot pairs found! self._markets has {len(self._markets)} items: {self._markets[:10]}...")
        return pairs

    def get_futures_pairs(self) -> list:
        """Get all USDT futures pairs from Gate.io.
        
        For futures mode, returns ALL available futures contracts.
        Uses direct API call to ensure we get the complete list.
        """
        try:
            # Method 1: Use CCXT's futures symbols if available
            futures_pairs = [s for s in self._markets if "/USDT:USDT" in s or ("USDT" in s and ":" in s)]
            logger.debug(f"get_futures_pairs: Found {len(futures_pairs)} futures pairs from CCXT market list ({len(self._markets)} total markets)")
            
            # If we got a good number of pairs (>100), return them
            if len(futures_pairs) > 100:
                logger.info(f"Got {len(futures_pairs)} futures pairs from CCXT market list")
                return futures_pairs
            
            # Method 2: Direct API call to get all futures contracts
            import requests
            url = "https://api.gateio.ws/api/v4/futures/usdt/contracts"
            logger.debug(f"get_futures_pairs: Fetching from direct API: {url}")
            response = requests.get(url, timeout=10)
            
            if response.status_code == 200:
                contracts = response.json()
                futures_pairs = [f"{c['name']}/USDT:USDT" for c in contracts]
                logger.info(f"Got {len(futures_pairs)} futures pairs from direct API")
                return futures_pairs
            
            logger.warning(f"Direct API returned status {response.status_code}: {response.text[:200]}")
            
        except Exception as e:
            logger.error(f"get_futures_pairs failed: {e}")
            import traceback
            logger.error(f"Traceback: {traceback.format_exc()}")
        
        # Fallback: return whatever we have
        logger.warning(f"get_futures_pairs returning {len(futures_pairs)} pairs (may be incomplete)")
        return futures_pairs

    def get_low_minimum_pairs(self, max_min_cost: float = 5.0) -> list:
        """
        Get pairs with low minimum order requirements.
        Essential for small accounts ($20).
        """
        low_min_pairs = []
        for symbol in self._markets:
            info = self.get_market_info(symbol)
            if info["min_cost"] <= max_min_cost:
                low_min_pairs.append({
                    "symbol": symbol,
                    "min_cost": info["min_cost"],
                    "min_amount": info["min_amount"],
                })
        return sorted(low_min_pairs, key=lambda x: x["min_cost"])
