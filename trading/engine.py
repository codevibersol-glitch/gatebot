"""
gatebot/trading/engine.py
Multi-pair BotEngine — optimized for small accounts ($20-1000).

Features:
- Micro position sizing (as low as $1-5 per trade)
- Confidence-based position sizing
- Dynamic risk management
- Proper futures leverage handling
- Queue-based GUI communication
"""

import threading
import time
import logging
import queue
from dataclasses import dataclass, field
from typing import Optional, Dict

from gatebot.trading.strategies import BaseStrategy, get_strategy
from gatebot.exchange.wrapper import ExchangeWrapper
from gatebot import config
from gatebot.utils import notifications

logger = logging.getLogger("gatebot.engine")


@dataclass
class Position:
    """Represents an open position."""
    symbol: str
    side: str  # 'buy' | 'sell'
    entry_price: float
    qty: float
    peak_price: float = 0.0  # for trailing stop
    order_id: Optional[str] = None
    atr_stop: Optional[float] = None
    stop_loss_price: Optional[float] = None
    take_profit_price: Optional[float] = None
    leverage: int = 1
    notional: float = 0.0  # USD value
    pnl_usd: float = 0.0
    pnl_pct: float = 0.0
    
    def update_pnl(self, current_price: float) -> None:
        """Update PnL based on current price."""
        sign = 1 if self.side == "buy" else -1
        self.pnl_pct = sign * (current_price - self.entry_price) / self.entry_price * 100.0
        self.pnl_usd = self.pnl_pct / 100.0 * self.notional
        
        # Update peak for trailing stop
        if self.side == "buy":
            self.peak_price = max(self.peak_price, current_price)
        else:
            self.peak_price = min(self.peak_price, current_price)


@dataclass
class BotConfig:
    """Configuration for one bot pair — optimized for small accounts."""
    symbol: str = "BTC/USDT"
    strategy_name: str = "Supertrend"
    strategy_params: dict = field(default_factory=dict)
    timeframe: str = "5m"
    dry_run: bool = True
    
    # Position sizing (optimized for $20 account)
    position_size_usd: float = 5.0  # Fixed USD amount per trade (better than %)
    position_size_pct: float = 25.0  # % of balance (alternative)
    use_fixed_usd: bool = True  # Use fixed USD amount
    
    # Risk management
    stop_loss_pct: float = 2.0
    take_profit_pct: float = 4.0
    trailing_stop: bool = True
    trailing_pct: float = 1.5
    use_atr_stop: bool = True
    atr_multiplier: float = 2.0
    
    # Leverage (futures only)
    use_leverage: bool = False
    leverage: int = 5
    margin_mode: str = "cross"  # 'cross' or 'isolated'
    
    # Execution
    interval: int = 60  # seconds between evaluations
    max_trades: int = 2  # max concurrent positions (conservative for small accounts)
    min_confidence: float = 0.6  # minimum signal confidence to trade
    product_type: str = "spot"
    
    # Advanced
    scale_in: bool = False  # Add to position on dips
    scale_out: bool = False  # Partial profit taking


class BotEngine:
    """
    Manages multiple (symbol → strategy) loops on daemon threads.
    Optimized for small accounts with strict risk management.
    """

    def __init__(self, exchange: ExchangeWrapper, gui_queue: queue.Queue) -> None:
        self.exchange = exchange
        self.gui_queue = gui_queue
        self._configs: list[BotConfig] = []
        self._positions: Dict[str, Position] = {}
        self._stop_event = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._trade_count = 0
        self._total_pnl = 0.0
        self._win_count = 0
        self._loss_count = 0
        
        # Cooldown tracking - prevent immediate re-entry after close
        self._last_close_time: Dict[str, float] = {}  # symbol -> timestamp
        self._cooldown_seconds = 30  # Wait 30 seconds after close before re-entering

    # ------------------------------------------------------------------ #
    # PUBLIC API
    # ------------------------------------------------------------------ #

    def configure(self, configs: list[BotConfig]) -> None:
        """Set bot pair configs (call before start)."""
        self._configs = configs
        logger.info(f"Configured {len(configs)} bot pairs")

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop_event.clear()
        self._thread = threading.Thread(
            target=self._run_loop, 
            daemon=True, 
            name="BotEngine"
        )
        self._thread.start()
        self._emit_log("🤖 Bot started")
        self._emit_status({"status": "running"})

    def stop(self) -> None:
        self._stop_event.set()
        if self._thread:
            self._thread.join(timeout=10)
        self._thread = None
        self._emit_log("⏹️ Bot stopped")
        self._emit_status({"status": "stopped"})

    def is_running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def get_positions(self) -> Dict[str, Position]:
        return dict(self._positions)

    def force_close(self, symbol: str) -> None:
        """Manually close an open position at current market price."""
        pos = self._positions.get(symbol)
        if pos is None:
            logger.warning(f"force_close: no position for {symbol}")
            return
        cfg = next((c for c in self._configs if c.symbol == symbol), None)
        if cfg is None:
            return
        try:
            ticker = self.exchange.fetch_ticker(symbol)
            price = ticker.get("last") or pos.entry_price
        except Exception:
            price = pos.entry_price
        self._close_position(cfg, pos, price, "MANUAL")

    def get_stats(self) -> dict:
        """Get trading statistics."""
        total_trades = self._win_count + self._loss_count
        win_rate = self._win_count / total_trades * 100 if total_trades > 0 else 0
        return {
            "total_trades": total_trades,
            "wins": self._win_count,
            "losses": self._loss_count,
            "win_rate": win_rate,
            "total_pnl": self._total_pnl,
            "open_positions": len(self._positions),
        }

    # ------------------------------------------------------------------ #
    # POSITION RECOVERY
    # ------------------------------------------------------------------ #

    def _recover_positions(self) -> None:
        """
        On (re)start, check exchange balance for each configured symbol.
        If we hold a non-trivial amount of the base currency, reconstruct a
        Position so the bot can manage SL/TP and display it in the UI.
        """
        self._emit_log("[RECOVER] Scanning exchange balance for open positions...")

        # Warn about any non-quote balances not covered by current configs
        try:
            full_balance = self.exchange.fetch_balance()
            _quote = {"USDT", "USDC", "BTC", "ETH", "BNB", "BUSD", "DAI"}
            configured_bases = {c.symbol.split("/")[0] for c in self._configs}
            for currency, info in full_balance.items():
                if currency in _quote:
                    continue
                total = float(info.get("total") or 0)
                if total <= 0:
                    continue
                if currency not in configured_bases:
                    self._emit_log(
                        f"⚠️  [RECOVER] Untracked holding: {total:.6f} {currency} "
                        f"→ set bot pair to {currency}/USDT to recover & manage this"
                    )
        except Exception:
            pass

        for cfg in self._configs:
            if cfg.symbol in self._positions:
                continue
            try:
                base = cfg.symbol.split("/")[0]   # "BTC3L" from "BTC3L/USDT"
                balance = self.exchange.fetch_balance()

                # Gate.io balance keys are the raw currency name — try both forms
                base_info = balance.get(base) or balance.get(base.upper()) or {}
                base_total = float(base_info.get("total") or base_info.get("free") or 0)

                self._emit_log(
                    f"[RECOVER] {cfg.symbol}: balance={base_total:.6f} {base} "
                    f"(keys: {list(balance.keys())[:8]}...)"
                )

                if base_total <= 0:
                    self._emit_log(f"[RECOVER] No {base} balance — no position to recover")
                    continue

                ticker = self.exchange.fetch_ticker(cfg.symbol)
                current_price = float(ticker.get("last") or 0)
                if not current_price:
                    self._emit_log(f"[RECOVER] Could not fetch price for {cfg.symbol}")
                    continue

                notional = base_total * current_price
                if notional < 0.5:
                    self._emit_log(f"[RECOVER] {base} balance too small (${notional:.4f}) — ignoring dust")
                    continue

                sl_price = current_price * (1 - cfg.stop_loss_pct / 100)
                tp_price = current_price * (1 + cfg.take_profit_pct / 100)

                pos = Position(
                    symbol=cfg.symbol,
                    side="buy",
                    entry_price=current_price,
                    qty=base_total,
                    peak_price=current_price,
                    stop_loss_price=sl_price,
                    take_profit_price=tp_price,
                    leverage=cfg.leverage if cfg.product_type != "spot" else 1,
                )
                self._positions[cfg.symbol] = pos
                self._emit_log(
                    f"✅ [RECOVER] Restored position: {base_total:.6f} {base} "
                    f"@ ${current_price:.4f} | notional=${notional:.2f} "
                    f"| SL:${sl_price:.4f} TP:${tp_price:.4f}"
                )
                self._emit_position_update(pos)

            except Exception as e:
                self._emit_log(f"[RECOVER] Error scanning {cfg.symbol}: {e}")
                logger.warning(f"Position recovery failed for {cfg.symbol}: {e}")

    # ------------------------------------------------------------------ #
    # MAIN LOOP
    # ------------------------------------------------------------------ #

    def _run_loop(self) -> None:
        """Main bot loop — evaluates all configured pairs."""
        logger.info(f"Bot loop started with {len(self._configs)} configurations")
        self._recover_positions()

        while not self._stop_event.is_set():
            for cfg in self._configs:
                if self._stop_event.is_set():
                    break
                try:
                    strategy = get_strategy(cfg.strategy_name, cfg.strategy_params)
                    logger.debug(f"Evaluating {cfg.symbol} with {cfg.strategy_name}")
                    self._execute_cycle(cfg, strategy)
                except Exception as e:
                    logger.error(f"Cycle error ({cfg.symbol}): {e}")
                    self._emit_log(f"❌ [ERROR] {cfg.symbol}: {e}")

            # Wait for next cycle
            interval = self._configs[0].interval if self._configs else 60
            logger.debug(f"Bot loop sleeping for {interval} seconds")
            self._stop_event.wait(timeout=interval)

    # ------------------------------------------------------------------ #
    # STRATEGY CYCLE
    # ------------------------------------------------------------------ #

    def _execute_cycle(self, cfg: BotConfig, strategy: BaseStrategy) -> None:
        """Execute one evaluation cycle for a symbol."""
        symbol = cfg.symbol
        mode   = "DRY" if cfg.dry_run else "LIVE"

        self._emit_log(f"[BOT] Cycle: {symbol} | {cfg.strategy_name} | {cfg.timeframe} | {mode}")

        # Fetch OHLCV data
        df = self.exchange.fetch_ohlcv(symbol, cfg.timeframe, limit=300)

        if df is None or df.empty:
            self._emit_log(f"[WARN] No OHLCV data for {symbol} on {cfg.timeframe}")
            return

        if len(df) < 50:
            self._emit_log(f"[WARN] Insufficient data for {symbol}: {len(df)} candles (need 50+)")
            return

        # Check existing position first (exit logic)
        if symbol in self._positions:
            pos = self._positions[symbol]
            self._emit_log(
                f"[POS] {symbol} {pos.side.upper()} @ ${pos.entry_price:.4f} | "
                f"PnL: {'+' if pos.pnl_usd >= 0 else ''}{pos.pnl_usd:.2f} USD"
            )
            self._check_exits(cfg, df)
            return

        # Check max trades limit
        total_open = len(self._positions)
        if total_open >= cfg.max_trades:
            self._emit_log(f"[BOT] Max trades reached ({total_open}/{cfg.max_trades})")
            return

        # Check cooldown - prevent re-entry immediately after close
        last_close = self._last_close_time.get(symbol, 0)
        if last_close > 0:
            elapsed = time.time() - last_close
            if elapsed < self._cooldown_seconds:
                remaining = int(self._cooldown_seconds - elapsed)
                self._emit_log(f"[COOLDOWN] {symbol}: Waiting {remaining}s before re-entry")
                return
            else:
                # Clear cooldown
                del self._last_close_time[symbol]

        # Get strategy signal
        result     = strategy.signal(df)
        action     = result.get("action")
        confidence = result.get("confidence", 0.5)

        # Always log what the strategy returned
        if action in ("buy", "sell"):
            self._emit_log(
                f"[SIGNAL] {symbol} {cfg.strategy_name}: {action.upper()} "
                f"(conf: {confidence:.0%}, min: {cfg.min_confidence:.0%})"
            )
        else:
            self._emit_log(f"[SIGNAL] {symbol} {cfg.strategy_name}: WAIT — no setup on current bar")

        # Filter by minimum confidence
        if confidence < cfg.min_confidence:
            self._emit_log(
                f"[SKIP] Confidence {confidence:.0%} below minimum {cfg.min_confidence:.0%}"
            )
            return

        if action not in ("buy", "sell"):
            return

        # Calculate position size (optimized for small accounts)
        qty, notional = self._calc_qty(cfg, df, action)
        if qty <= 0 or notional <= 0:
            return

        # Get ATR stop if available
        atr_stop = result.get("atr_stop")
        
        # Calculate stop-loss and take-profit prices
        current_price = float(df["close"].iloc[-1])
        stop_loss_price = None
        take_profit_price = None
        
        if cfg.use_atr_stop and atr_stop:
            if action == "buy":
                stop_loss_price = current_price - atr_stop
            else:
                stop_loss_price = current_price + atr_stop
        else:
            sl_distance = current_price * (cfg.stop_loss_pct / 100)
            if action == "buy":
                stop_loss_price = current_price - sl_distance
            else:
                stop_loss_price = current_price + sl_distance
        
        tp_distance = current_price * (cfg.take_profit_pct / 100)
        if action == "buy":
            take_profit_price = current_price + tp_distance
        else:
            take_profit_price = current_price - tp_distance

        # Set leverage for futures
        if cfg.product_type != "spot" and cfg.use_leverage:
            self.exchange.set_leverage(symbol, cfg.leverage, cfg.margin_mode)

        # Place order
        if not cfg.dry_run:
            params = {
                "clientOrderId": f"{symbol.replace('/', '')}_{int(time.time())}",
            }
            if cfg.product_type != "spot":
                params["reduceOnly"] = False
            
            order = self.exchange.place_order(
                symbol, action, "market", qty,
                stop_loss_price=stop_loss_price,
                take_profit_price=take_profit_price,
                params=params
            )
            
            if order is None:
                self._emit_log(f"⚠️ Order placement failed: {symbol}")
                return
            
            order_id = order.get("id")
        else:
            order_id = f"DRY-{symbol}-{int(time.time())}"

        # Create position
        pos = Position(
            symbol=symbol,
            side=action,
            entry_price=current_price,
            qty=qty,
            peak_price=current_price,
            order_id=order_id,
            atr_stop=atr_stop,
            stop_loss_price=stop_loss_price,
            take_profit_price=take_profit_price,
            leverage=cfg.leverage if cfg.product_type != "spot" else 1,
            notional=notional,
        )
        self._positions[symbol] = pos

        # Log entry
        tag = "[DRY]" if cfg.dry_run else ""
        lev_str = f" {cfg.leverage}x" if cfg.product_type != "spot" else ""
        msg = (f"{tag} 🟢 ENTER {action.upper()} {qty:.6f} {symbol}{lev_str} "
               f"@ ${current_price:.4f} | Notional: ${notional:.2f} | "
               f"SL: ${stop_loss_price:.4f} TP: ${take_profit_price:.4f} | "
               f"Conf: {confidence:.0%}")
        
        self._emit_log(msg)
        self._emit_trade({
            "type": "entry",
            "symbol": symbol,
            "side": action,
            "qty": qty,
            "price": current_price,
            "notional": notional,
            "leverage": cfg.leverage if cfg.product_type != "spot" else 1,
            "stop_loss": stop_loss_price,
            "take_profit": take_profit_price,
            "confidence": confidence,
            "dry": cfg.dry_run,
        })
        self._notify(f"🟢 Entry: {symbol}", f"{action.upper()} @ ${current_price:.4f}")

    # ------------------------------------------------------------------ #
    # EXIT LOGIC
    # ------------------------------------------------------------------ #

    def _check_exits(self, cfg: BotConfig, df) -> None:
        """Check exit conditions for open position."""
        symbol = cfg.symbol
        pos = self._positions.get(symbol)
        if pos is None:
            return

        current_price = float(df["close"].iloc[-1])
        pos.update_pnl(current_price)

        # Update GUI with position info
        self._emit_position_update(pos)

        exit_reason = None
        exit_price = current_price

        # Stop-loss check
        if pos.stop_loss_price:
            if pos.side == "buy" and current_price <= pos.stop_loss_price:
                exit_reason = "STOP-LOSS"
            elif pos.side == "sell" and current_price >= pos.stop_loss_price:
                exit_reason = "STOP-LOSS"

        # Take-profit check
        if not exit_reason and pos.take_profit_price:
            if pos.side == "buy" and current_price >= pos.take_profit_price:
                exit_reason = "TAKE-PROFIT"
            elif pos.side == "sell" and current_price <= pos.take_profit_price:
                exit_reason = "TAKE-PROFIT"

        # Trailing stop check
        if not exit_reason and cfg.trailing_stop:
            if pos.side == "buy":
                trail_stop = pos.peak_price * (1 - cfg.trailing_pct / 100)
                if current_price <= trail_stop:
                    exit_reason = "TRAILING-STOP"
            else:
                trail_stop = pos.peak_price * (1 + cfg.trailing_pct / 100)
                if current_price >= trail_stop:
                    exit_reason = "TRAILING-STOP"

        # Close position if exit triggered
        if exit_reason:
            self._close_position(cfg, pos, exit_price, exit_reason)

    def _close_position(self, cfg: BotConfig, pos: Position,
                        exit_price: float, reason: str) -> None:
        """Close position and record result."""
        # Calculate final PnL
        sign = 1 if pos.side == "buy" else -1
        pnl_pct = sign * (exit_price - pos.entry_price) / pos.entry_price * 100.0
        pnl_usd = pnl_pct / 100.0 * pos.notional

        # Update stats
        self._total_pnl += pnl_usd
        if pnl_usd > 0:
            self._win_count += 1
        else:
            self._loss_count += 1

        # Close on exchange (live mode)
        if not cfg.dry_run:
            close_side = "sell" if pos.side == "buy" else "buy"
            
            # For SPOT: simple market order (no reduceOnly)
            # For FUTURES: use reduceOnly
            params = {
                "clientOrderId": f"{pos.symbol.replace('/', '')}_close_{int(time.time())}",
            }
            
            # Only add reduceOnly for futures
            if hasattr(cfg, 'product_type') and cfg.product_type != 'spot':
                params["reduceOnly"] = True
            
            logger.info(f"[FORCE SELL] Placing market {close_side} order for {pos.qty} {pos.symbol}")
            result = self.exchange.place_order(pos.symbol, close_side, "market", pos.qty, params=params)
            
            if result:
                logger.info(f"[FORCE SELL] Order placed: {result.get('id', 'N/A')}")
            else:
                logger.error("[FORCE SELL] Order failed!")

        # Record close time for cooldown
        self._last_close_time[pos.symbol] = time.time()
        
        # Remove position
        del self._positions[pos.symbol]

        # Log exit
        tag = "[DRY]" if cfg.dry_run else ""
        sign_str = "+" if pnl_usd >= 0 else ""
        emoji = "💰" if pnl_usd > 0 else ("💔" if pnl_usd < 0 else "😐")
        msg = (f"{tag} {emoji} EXIT {pos.symbol} [{reason}] @ ${exit_price:.4f} | "
               f"PnL: {sign_str}{pnl_usd:.2f} USD ({sign_str}{pnl_pct:.2f}%)")

        self._emit_log(msg)
        self._emit_trade({
            "type": "exit",
            "symbol": pos.symbol,
            "side": pos.side,
            "qty": pos.qty,
            "entry": pos.entry_price,
            "exit": exit_price,
            "pnl_usd": pnl_usd,
            "pnl_pct": pnl_pct,
            "reason": reason,
            "dry": cfg.dry_run,
        })
        # Notify UI position is closed
        try:
            self.gui_queue.put_nowait({
                "type": "position_update",
                "data": {"symbol": pos.symbol, "closed": True}
            })
        except Exception:
            pass
        self._notify(f"{emoji} Exit: {pos.symbol}", f"[{reason}] PnL: {sign_str}${pnl_usd:.2f}")

    # ------------------------------------------------------------------ #
    # POSITION SIZING (Optimized for Small Accounts)
    # ------------------------------------------------------------------ #

    def _calc_qty(self, cfg: BotConfig, df, side: str) -> tuple:
        """
        Calculate position size optimized for small accounts.
        Returns: (quantity, notional_usd)
        """
        current_price = float(df["close"].iloc[-1])
        
        if cfg.dry_run:
            # Paper trading: use fixed USD or percentage
            if cfg.use_fixed_usd:
                notional = cfg.position_size_usd
            else:
                # Estimate balance for paper trading
                estimated_balance = 100.0  # Assume $100 for paper
                notional = estimated_balance * (cfg.position_size_pct / 100.0)
            
            qty = notional / current_price
            return round(qty, 8), notional

        # Live trading: get actual balance
        balance = self.exchange.fetch_unified_balance()
        usdt_entry = balance.get("USDT", {})
        usdt_free  = usdt_entry.get("free",  0.0) or 0.0
        usdt_total = usdt_entry.get("total", 0.0) or 0.0

        # Use free balance; fall back to total if Gate.io shows free=0 but total>0
        available = usdt_free if usdt_free > 0 else usdt_total

        self._emit_log(f"[BALANCE] USDT free={usdt_free:.4f} total={usdt_total:.4f} using={available:.4f}")

        if available <= 0:
            self._emit_log(f"⚠️ No USDT balance available (free={usdt_free}, total={usdt_total})")
            return 0.0, 0.0

        # Calculate position size
        if cfg.use_fixed_usd:
            notional = min(cfg.position_size_usd, available * 0.9)  # Keep 10% buffer
        else:
            notional = available * (cfg.position_size_pct / 100.0)

        # Get market info for validation
        market_info = self.exchange.get_market_info(cfg.symbol)
        min_cost = market_info.get("min_cost", 1.0)
        min_amount = market_info.get("min_amount", 0.0)

        # Ensure minimum order size
        if notional < min_cost:
            self._emit_log(f"⚠️ {cfg.symbol}: Notional ${notional:.2f} < min ${min_cost}")
            if available >= min_cost:
                notional = min_cost
            else:
                return 0.0, 0.0
        
        # Calculate quantity
        qty = notional / current_price
        
        # Ensure minimum amount
        if qty < min_amount:
            self._emit_log(f"⚠️ {cfg.symbol}: Qty {qty} < min {min_amount}")
            return 0.0, 0.0
        
        # Apply precision
        precision = market_info.get("precision_amount", 8)
        qty = round(qty, int(precision))
        
        # Recalculate notional after rounding
        notional = qty * current_price
        
        # Apply leverage for futures
        if cfg.product_type != "spot" and cfg.use_leverage:
            notional *= cfg.leverage
        
        return qty, notional

    # ------------------------------------------------------------------ #
    # QUEUE HELPERS
    # ------------------------------------------------------------------ #

    def _emit_log(self, msg: str) -> None:
        try:
            self.gui_queue.put_nowait({"type": "log", "data": msg})
        except queue.Full:
            pass

    def _emit_trade(self, data: dict) -> None:
        try:
            self.gui_queue.put_nowait({"type": "bot_trade", "data": data})
        except queue.Full:
            pass

    def _emit_position_update(self, pos: Position) -> None:
        try:
            self.gui_queue.put_nowait({
                "type": "position_update",
                "data": {
                    "symbol": pos.symbol,
                    "side": pos.side,
                    "qty": pos.qty,
                    "entry": pos.entry_price,
                    "current": pos.peak_price,
                    "pnl_pct": pos.pnl_pct,
                    "pnl_usd": pos.pnl_usd,
                    "leverage": pos.leverage,
                    "sl_price": pos.stop_loss_price,
                    "tp_price": pos.take_profit_price,
                }
            })
        except queue.Full:
            pass

    def _emit_status(self, data: dict) -> None:
        try:
            self.gui_queue.put_nowait({"type": "bot_status", "data": data})
        except queue.Full:
            pass

    def _notify(self, title: str, msg: str) -> None:
        try:
            self.gui_queue.put_nowait({"type": "notification", "data": {"title": title, "msg": msg}})
        except queue.Full:
            pass

        if config.TELEGRAM_ENABLED:
            notifications.telegram_notify(config.TELEGRAM_BOT_TOKEN, config.TELEGRAM_CHAT_ID, title, msg)
