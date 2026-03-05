"""
gatebot/exchange/wrapper.py
Production-ready Gate.io integration via CCXT.
Thread-safe, retry-enabled, with proper testnet support.
"""

import threading
import time
import logging
import math
from typing import Optional, Dict, Any

import pandas as pd

try:
    import ccxt
    CCXT_AVAILABLE = True
except ImportError:
    CCXT_AVAILABLE = False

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

    def __init__(self) -> None:
        self.exchange: Optional[object] = None
        self.is_connected: bool = False
        self.is_testnet: bool = False
        self.product_type: str = "spot"  # 'spot', 'futures_usdt', 'futures_dlt'
        self._api_key: str = ""
        self._api_secret: str = ""
        self._lock = threading.Lock()
        self._markets: list = []
        self._market_info: Dict[str, Any] = {}  # Cache market info
        self._last_request_time: float = 0
        self._request_count: int = 0

    # ---- Connection --------------------------------------------------

    def connect(self, api_key: str, api_secret: str, testnet: bool, product_type: str = "spot") -> tuple:
        if not CCXT_AVAILABLE:
            return False, "ccxt not installed. Run: pip install ccxt"
        try:
            self._api_key = api_key
            self._api_secret = api_secret
            self.is_testnet = testnet
            self.product_type = product_type

            # Configure exchange type
            options = {"defaultType": product_type}
            if product_type != "spot":
                options["unifiedAccount"] = True
                options["adjustForTimezone"] = True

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
                    "min_cost": market.get("limits", {}).get("cost", {}).get("min", 0),
                    "min_amount": market.get("limits", {}).get("amount", {}).get("min", 0),
                    "min_price": market.get("limits", {}).get("price", {}).get("min", 0),
                    "precision_amount": market.get("precision", {}).get("amount", 8),
                    "precision_price": market.get("precision", {}).get("price", 8),
                    "type": market.get("type", "spot"),
                    "contract": market.get("contract", False),
                    "contract_size": market.get("contractSize", 1),
                }
        except Exception as e:
            logger.error(f"Error caching market info: {e}")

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
        if not self.is_connected:
            return {}
        try:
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
        
        # Check for zero volume (stale data)
        if df["volume"].iloc[-5:].sum() == 0:
            return False
        
        # Check for extreme price gaps (>20% in one candle)
        for i in range(1, len(df)):
            gap = abs(df["close"].iloc[i] / df["close"].iloc[i-1] - 1)
            if gap > 0.2:  # 20% gap
                logger.warning(f"Extreme price gap detected: {gap:.2%}")
        
        return True

    def fetch_order_book(self, symbol: str, limit: int = 10) -> dict:
        if not self.is_connected:
            return {"bids": [], "asks": []}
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
            return self._with_retry(self.exchange.fetch_my_trades, symbol, limit=limit) or []
        except Exception as e:
            logger.error(f"fetch_my_trades: {e}")
            return []

    def fetch_positions(self) -> list:
        if not self.is_connected:
            return []
        try:
            return self._with_retry(self.exchange.fetch_positions) or []
        except Exception:
            return []

    # ---- Leverage Management (Futures) -------------------------------

    def set_leverage(self, symbol: str, leverage: int, margin_mode: str = "cross") -> bool:
        """
        Set leverage for futures position.
        
        Args:
            symbol: Trading pair (e.g., "BTC/USDT:USDT")
            leverage: Leverage multiplier (1-100)
            margin_mode: "cross" or "isolated"
        """
        if not self.is_connected or self.product_type == "spot":
            return False
        
        with self._lock:
            try:
                # Set margin mode
                self._with_retry(
                    self.exchange.set_margin_mode,
                    margin_mode,
                    symbol
                )
                
                # Set leverage
                self._with_retry(
                    self.exchange.set_leverage,
                    leverage,
                    symbol
                )
                
                logger.info(f"Set {leverage}x {margin_mode} leverage for {symbol}")
                return True
                
            except Exception as e:
                logger.error(f"set_leverage: {e}")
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
        
        # Calculate notional value
        notional = amount * price
        
        # Check minimum cost (Gate.io spot minimum ~$5)
        if info["min_cost"] > 0 and notional < info["min_cost"]:
            return False, f"Minimum order: ${info['min_cost']} (got ${notional:.2f})", 0, 0
            
        # Check minimum amount
        if info["min_amount"] > 0 and amount < info["min_amount"]:
            return False, f"Minimum amount: {info['min_amount']} (got {amount})", 0, 0
        
        # Adjust precision - handle both int and float precision values
        precision_amt = info.get("precision_amount", 8)
        precision_prc = info.get("precision_price", 2)
        
        # If precision is very small (< 1), it's the actual precision value
        # Convert to decimal places
        if precision_amt < 1:
            precision_amt = abs(int(math.log10(precision_amt))) if precision_amt > 0 else 8
        elif precision_amt == 0:
            precision_amt = 8
        else:
            precision_amt = int(precision_amt)

        if precision_prc < 1:
            precision_prc = abs(int(math.log10(precision_prc))) if precision_prc > 0 else 2
        elif precision_prc == 0:
            precision_prc = 2
        else:
            precision_prc = int(precision_prc)
        
        # Round to precision (cap at reasonable values)
        adjusted_amount = round(amount, min(precision_amt, 8))
        adjusted_price = round(price, min(precision_prc, 8))
        
        # Ensure amount is not rounded to zero
        if adjusted_amount <= 0:
            adjusted_amount = amount
            
        return True, "", adjusted_amount, adjusted_price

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
                
                # Add reduce-only for futures closes
                if self.product_type != "spot":
                    order_params["reduceOnly"] = order_params.get("reduceOnly", False)
                
                # Gate.io special handling for market orders
                if order_type == "market" and self.product_type == "spot":
                    order_params["type"] = "market"
                    order_params["account_type"] = "spot"
                    
                    # For market BUY on Gate.io spot: need to pass cost in params
                    if side == "buy":
                        # Get current price
                        if price is None:
                            ticker = self.fetch_ticker(symbol)
                            price = ticker.get('last', 0)
                        
                        # For Gate.io, pass cost as separate param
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
                
                # Place stop-loss if specified
                if stop_loss_price and self.product_type != "spot":
                    self._place_stop_order(symbol, side, stop_loss_price, "stop_loss", adj_amount)
                
                # Place take-profit if specified
                if take_profit_price and self.product_type != "spot":
                    self._place_stop_order(symbol, side, take_profit_price, "take_profit", adj_amount)
                
                logger.info(f"✓ ORDER {side.upper()} {adj_amount} {symbol} @ {adj_price or 'MARKET'} → id={order.get('id')}")
                return order
                
            except Exception as e:
                error_msg = str(e)
                logger.error(f"place_order: {error_msg}")
                logger.error(f"  Symbol: {symbol}, Side: {side}, Amount: {amount}, Adjusted: {adj_amount}")
                logger.error(f"  Type: {order_type}, Price: {price}, Params: {params}")
                return None

    def _place_stop_order(self, symbol: str, side: str, trigger_price: float,
                          stop_type: str, amount: float) -> Optional[dict]:
        """Place stop-loss or take-profit order for futures."""
        try:
            # Gate.io stop order parameters
            params = {
                "stopPrice": trigger_price,
                "stop": stop_type,
                "reduceOnly": True,
            }
            
            close_side = "sell" if side == "buy" else "buy"
            
            order = self._with_retry(
                self.exchange.create_order,
                symbol,
                "stop_market",
                close_side,
                amount,
                None,
                params
            )
            
            logger.info(f"✓ {stop_type.upper()} order: {trigger_price} for {symbol}")
            return order
            
        except Exception as e:
            logger.error(f"_place_stop_order: {e}")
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
        """Get all USDT trading pairs."""
        return [s for s in self._markets if "USDT" in s]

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
