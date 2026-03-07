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
        # Use notional so futures (integer contracts) calculate correctly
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
    product_type: str = "unified"  # UNIFIED ACCOUNT
    
    # Advanced
    scale_in: bool = False  # Add to position on dips
    scale_out: bool = False  # Partial profit taking


class BotEngine:
    """
    Manages multiple (symbol → strategy) loops on daemon threads.
    Optimized for small accounts with strict risk management.
    """

    def __init__(
        self,
        exchange: ExchangeWrapper,
        gui_queue: queue.Queue,
        global_max_positions: int = 3,
        rescan_callback=None,
    ) -> None:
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

        # Global position ceiling (enforced across all configs)
        self._global_max_positions: int = global_max_positions
        # Callback fired (in daemon thread) when a position closes and a slot opens
        self._rescan_callback = rescan_callback
        # Lock protecting _configs for concurrent reads/writes
        self._config_lock = threading.Lock()

        # Cooldown tracking - prevent immediate re-entry after close
        self._last_close_time: Dict[str, float] = {}  # symbol -> timestamp
        self._cooldown_seconds = config.SCANNER_COOLDOWN_SECONDS

        # Telegram position summary
        self._last_summary_time: float = 0
        self._summary_interval: int = 0  # DISABLED - Telegram summaries turned off
        self._summary_sent: bool = False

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
        """Manually close an open position at current market price.

        Works even if the position is not in local state (orphaned wallet balance).
        """
        pos = self._positions.get(symbol)

        # Always check actual spot balance — source of truth is the exchange
        base = symbol.split("/")[0]
        try:
            balance = self.exchange.fetch_balance()
            qty_to_sell = float((balance.get(base) or {}).get("free", 0) or 0)
        except Exception as e:
            self._emit_log(f"[ERROR] force_close: could not fetch balance for {base}: {e}")
            return

        if qty_to_sell <= 0:
            self._emit_log(f"[WARN] force_close: no {base} balance on Gate.io — already sold?")
            if pos is not None:
                del self._positions[symbol]
            # Clear UI slot regardless
            try:
                self.gui_queue.put_nowait({"type": "position_update",
                                           "data": {"symbol": symbol, "closed": True}})
            except Exception:
                pass
            return

        # Fetch current price
        try:
            ticker = self.exchange.fetch_ticker(symbol)
            price = float(ticker.get("last") or 0)
        except Exception:
            price = 0.0
        if not price and pos:
            price = pos.entry_price
        if not price:
            self._emit_log(f"[ERROR] force_close: cannot determine price for {symbol}")
            return

        # Dust check — can't sell below exchange minimum
        if qty_to_sell * price < 2.0:
            self._emit_log(f"[DUST] force_close: {symbol} ${qty_to_sell * price:.4f} is dust — discarding")
            if pos is not None:
                del self._positions[symbol]
            try:
                self.gui_queue.put_nowait({"type": "position_update",
                                           "data": {"symbol": symbol, "closed": True}})
            except Exception:
                pass
            return

        self._emit_log(f"[FORCE SELL] Selling {qty_to_sell} {base} @ ~${price:.4f}")
        params = {
            "clientOrderId": f"{symbol.replace('/', '').replace(':', '')}_close_{int(time.time())}",
            "type": "market",
            "account_type": "spot",
        }
        result = self.exchange.place_order(symbol, "sell", "market", qty_to_sell, params=params)

        if not result:
            self._emit_log(f"[SELL FAILED] force_close: order rejected for {symbol}")
            return

        self._emit_log(f"[FORCE SELL] Done: {symbol} order id={result.get('id', 'N/A')}")

        # Clean up local state if position was tracked
        if pos is not None:
            sign = 1 if pos.side == "buy" else -1
            pnl_pct = sign * (price - pos.entry_price) / pos.entry_price * 100.0
            pnl_usd = pnl_pct / 100.0 * pos.notional
            self._total_pnl += pnl_usd
            if pnl_usd > 0:
                self._win_count += 1
            else:
                self._loss_count += 1
            sign_str = "+" if pnl_usd >= 0 else ""
            self._emit_log(
                f"💰 EXIT {symbol} [MANUAL] @ ${price:.4f} | "
                f"PnL: {sign_str}{pnl_usd:.2f} USD ({sign_str}{pnl_pct:.2f}%)"
            )
            self._emit_trade({
                "type": "exit", "symbol": symbol, "side": pos.side,
                "qty": qty_to_sell, "entry": pos.entry_price, "exit": price,
                "pnl_usd": pnl_usd, "pnl_pct": pnl_pct, "reason": "MANUAL",
            })
            del self._positions[symbol]
            self._last_close_time[symbol] = time.time()
            self._notify(f"💰 Exit: {symbol}", f"[MANUAL] @ ${price:.4f}")

        # Always notify UI to clear the slot, even for orphaned positions
        try:
            self.gui_queue.put_nowait({"type": "position_update",
                                       "data": {"symbol": symbol, "closed": True}})
        except Exception:
            pass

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

    def update_configs(self, new_configs: list) -> None:
        """
        Atomically replace the config list while keeping configs for symbols
        that have open positions. Safe to call from any thread.
        """
        with self._config_lock:
            active_symbols = set(self._positions.keys())
            # Preserve configs for symbols with open positions
            kept = [c for c in self._configs if c.symbol in active_symbols]
            existing = {c.symbol for c in kept}
            # Add new configs only for symbols not already managed
            added = [c for c in new_configs if c.symbol not in existing]
            self._configs = kept + added
            self._emit_log(
                f"[CONFIG] Updated: kept={len(kept)} (open positions), "
                f"added={len(added)}, total={len(self._configs)}"
            )

    # ------------------------------------------------------------------ #
    # POSITION RECOVERY
    # ------------------------------------------------------------------ #

    def _recover_positions(self) -> None:
        """
        On (re)start, check exchange balance for each configured symbol.
        If we hold a non-trivial amount of the base currency, reconstruct a
        Position so the bot can manage SL/TP and display it in the UI.

        Tries to fetch actual entry price from order history.
        """
        self._emit_log("[RECOVER] Scanning exchange balance for open positions...")

        # First pass: recover positions for configured symbols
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

                # Get actual average cost basis from exchange API
                entry_price = None
                try:
                    cost_info = self.exchange.get_average_cost(cfg.symbol)
                    if 'average_cost' in cost_info:
                        entry_price = cost_info['average_cost']
                        self._emit_log(
                            f"[RECOVER] {cfg.symbol}: Found ACTUAL avg cost from API: "
                            f"${entry_price:.4f} ({cost_info['trade_count']} trades)"
                        )
                except Exception as cost_error:
                    self._emit_log(f"[RECOVER] {cfg.symbol}: Could not fetch avg cost: {cost_error}")

                # Fallback to current price if no trade history
                ticker = self.exchange.fetch_ticker(cfg.symbol)
                current_price = float(ticker.get("last") or 0)
                if not current_price:
                    self._emit_log(f"[RECOVER] {cfg.symbol}: Could not fetch price")
                    continue

                # Use actual entry price if found, otherwise use current price
                if entry_price is None:
                    entry_price = current_price
                    self._emit_log(f"[RECOVER] {cfg.symbol}: Using current price ${current_price:.4f} as entry (no trade history)")

                notional = base_total * entry_price
                if notional < 2.0:
                    self._emit_log(f"[RECOVER] {base} balance too small (${notional:.4f}) — ignoring dust (<$2)")
                    continue

                sl_price = entry_price * (1 - cfg.stop_loss_pct / 100)
                tp_price = entry_price * (1 + cfg.take_profit_pct / 100)

                pos = Position(
                    symbol=cfg.symbol,
                    side="buy",
                    entry_price=entry_price,
                    qty=base_total,
                    peak_price=current_price,
                    stop_loss_price=sl_price,
                    take_profit_price=tp_price,
                    leverage=cfg.leverage if cfg.product_type != "spot" else 1,
                    notional=notional,
                )
                self._positions[cfg.symbol] = pos
                self._emit_log(
                    f"✅ [RECOVER] Restored position: {base_total:.6f} {base} "
                    f"@ ${entry_price:.4f} (current: ${current_price:.4f}) | notional=${notional:.2f} "
                    f"| SL:${sl_price:.4f} TP:${tp_price:.4f}"
                )
                self._emit_position_update(pos, current_price)

            except Exception as e:
                self._emit_log(f"[RECOVER] Error scanning {cfg.symbol}: {e}")
                logger.warning(f"Position recovery failed for {cfg.symbol}: {e}")

        # Second pass: recover positions for untracked holdings (balances without configs)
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
                    
                symbol = f"{currency}/USDT"
                
                # Skip if already recovered or has a config
                if symbol in self._positions:
                    continue
                if currency in configured_bases:
                    continue
                
                # Get current price
                try:
                    ticker = self.exchange.fetch_ticker(symbol)
                    current_price = float(ticker.get("last") or 0)
                    if not current_price:
                        self._emit_log(f"[RECOVER] {symbol}: Could not fetch price — skipping")
                        continue
                except Exception:
                    self._emit_log(f"[RECOVER] {symbol}: No market found — skipping")
                    continue
                
                # Get actual average cost basis from exchange API
                entry_price = None
                try:
                    cost_info = self.exchange.get_average_cost(symbol)
                    if 'average_cost' in cost_info:
                        entry_price = cost_info['average_cost']
                        self._emit_log(
                            f"[RECOVER] {symbol}: Found ACTUAL avg cost from API: "
                            f"${entry_price:.4f} ({cost_info['trade_count']} trades)"
                        )
                except Exception as cost_error:
                    self._emit_log(f"[RECOVER] {symbol}: Could not fetch avg cost: {cost_error}")
                
                # Fallback to current price if no trade history
                if entry_price is None:
                    entry_price = current_price
                    self._emit_log(f"[RECOVER] {symbol}: Using current price ${current_price:.4f} as entry (no trade history)")
                
                notional = total * entry_price
                if notional < 2.0:
                    self._emit_log(f"[RECOVER] {currency} balance too small (${notional:.4f}) — ignoring dust (<$2)")
                    continue
                
                # Use default SL/TP percentages from config
                sl_price = entry_price * (1 - config.AUTO_DEFAULT_SL_PCT / 100)
                tp_price = entry_price * (1 + config.AUTO_DEFAULT_TP_PCT / 100)
                
                pos = Position(
                    symbol=symbol,
                    side="buy",
                    entry_price=entry_price,
                    qty=total,
                    peak_price=current_price,
                    stop_loss_price=sl_price,
                    take_profit_price=tp_price,
                    leverage=1,
                    notional=notional,
                )
                self._positions[symbol] = pos
                self._emit_log(
                    f"✅ [RECOVER] Restored UNTRACKED position: {total:.6f} {currency} "
                    f"@ ${entry_price:.4f} (current: ${current_price:.4f}) | notional=${notional:.2f} "
                    f"| SL:${sl_price:.4f} TP:${tp_price:.4f}"
                )
                self._emit_position_update(pos, current_price)
                
        except Exception as e:
            self._emit_log(f"[RECOVER] Error scanning untracked holdings: {e}")
            logger.warning(f"Untracked holdings recovery failed: {e}")

    # ------------------------------------------------------------------ #
    # MAIN LOOP
    # ------------------------------------------------------------------ #

    def _run_loop(self) -> None:
        """Main bot loop — evaluates all configured pairs."""
        logger.info(f"Bot loop started with {len(self._configs)} configurations")
        self._recover_positions()

        # Send initial position summary after startup
        self._last_summary_time = time.time() - self._summary_interval  # Send first summary soon

        _last_cycle_wall = time.time()
        _SLEEP_GAP_THRESHOLD = 90  # seconds — if gap > this, assume computer slept

        while not self._stop_event.is_set():
            # ── Sleep/wake detection ──────────────────────────────────────
            now = time.time()
            gap = now - _last_cycle_wall
            if gap > _SLEEP_GAP_THRESHOLD:
                self._emit_log(
                    f"⏰ [WAKE] Detected {gap:.0f}s gap — computer may have slept. "
                    f"Re-syncing positions from exchange..."
                )
                # Clear stale local state and re-recover from exchange
                stale = list(self._positions.keys())
                self._positions.clear()
                for sym in stale:
                    try:
                        self.gui_queue.put_nowait({
                            "type": "position_update",
                            "data": {"symbol": sym, "closed": True},
                        })
                    except Exception:
                        pass
                self._recover_positions()
            _last_cycle_wall = now
            # ─────────────────────────────────────────────────────────────

            # Snapshot configs under lock so update_configs() is thread-safe
            with self._config_lock:
                configs_snapshot = list(self._configs)

            # Batch-fetch real-time prices for all open positions in ONE API call
            price_map: dict = {}
            if self._positions:
                try:
                    tickers = self.exchange.fetch_tickers(list(self._positions.keys()))
                    for sym, tick in tickers.items():
                        p = float(tick.get("last") or tick.get("close") or 0)
                        if p > 0:
                            price_map[sym] = p
                except Exception as e:
                    logger.debug(f"Batch ticker fetch failed: {e}")

            # CRITICAL: Check exits for ALL open positions FIRST (before new entries)
            for symbol, pos in list(self._positions.items()):
                current_price = price_map.get(symbol)
                if not current_price:
                    # Fetch current price if not in batch
                    try:
                        ticker = self.exchange.fetch_ticker(symbol)
                        current_price = float(ticker.get("last") or 0)
                    except Exception:
                        continue
                if current_price:
                    # Find matching config or use defaults
                    matching_cfg = next((c for c in configs_snapshot if c.symbol == symbol), None)
                    if matching_cfg:
                        self._check_exits(matching_cfg, current_price)
                    else:
                        # No config — create temp config with defaults for exit check
                        # Infer product type from position symbol (:USDT = futures_usdt)
                        is_futures = ":USDT" in symbol or ":USD" in symbol
                        temp_cfg = BotConfig(
                            symbol=symbol,
                            stop_loss_pct=2.0,
                            take_profit_pct=1.5,
                            trailing_stop=True,
                            trailing_pct=1.5,
                            product_type="futures_usdt" if is_futures else "spot",
                            leverage=5,
                        )
                        self._check_exits(temp_cfg, current_price)

            for cfg in configs_snapshot:
                if self._stop_event.is_set():
                    break
                try:
                    strategy = get_strategy(cfg.strategy_name, cfg.strategy_params)
                    logger.debug(f"Evaluating {cfg.symbol} with {cfg.strategy_name}")
                    self._execute_cycle(cfg, strategy, price_map)
                except Exception as e:
                    logger.error(f"Cycle error ({cfg.symbol}): {e}")
                    self._emit_log(f"❌ [ERROR] {cfg.symbol}: {e}")

            # Send periodic position summary via Telegram
            self._send_position_summary()

            # Wait for next cycle
            with self._config_lock:
                interval = self._configs[0].interval if self._configs else 60
            logger.debug(f"Bot loop sleeping for {interval} seconds")
            self._stop_event.wait(timeout=interval)
    
    def _send_position_summary(self) -> None:
        """Send periodic position summary via Telegram with REAL-TIME API data."""
        now = time.time()
        
        # Check if it's time to send summary
        if now - self._last_summary_time < self._summary_interval:
            return
        
        # Only send if we have positions
        if not self._positions:
            return
        
        try:
            # Fetch REAL data from API for each position
            summary_lines = []
            total_pnl = 0.0
            total_value = 0.0
            total_cost_basis = 0.0
            verification_warnings = []
            
            for symbol, pos in self._positions.items():
                # Get current price from exchange
                ticker = self.exchange.fetch_ticker(symbol)
                current_price = ticker.get('last', pos.entry_price) if ticker else pos.entry_price
                
                # Get ACTUAL average cost basis from API (REAL entry price)
                cost_info = self.exchange.get_average_cost(symbol)
                if 'average_cost' in cost_info:
                    # Use REAL average cost from API
                    avg_cost = cost_info['average_cost']
                    cost_basis = cost_info['total_cost']
                    
                    # Calculate REAL PnL based on actual cost basis
                    current_value = pos.qty * current_price
                    position_pnl = current_value - cost_basis
                    position_pnl_pct = (position_pnl / cost_basis * 100) if cost_basis > 0 else 0
                    
                    self._emit_log(
                        f"[PnL] {symbol}: Cost=${cost_basis:.2f}, "
                        f"Value=${current_value:.2f}, PnL=${position_pnl:.2f} ({position_pnl_pct:+.2f}%)"
                    )
                else:
                    # Fallback to old calculation if no trade history
                    avg_cost = pos.entry_price
                    cost_basis = pos.qty * pos.entry_price
                    current_value = pos.qty * current_price
                    position_pnl = current_value - cost_basis
                    position_pnl_pct = (position_pnl / cost_basis * 100) if cost_basis > 0 else 0
                
                total_pnl += position_pnl
                total_value += current_value
                total_cost_basis += cost_basis
                
                # Verify position against exchange (spot symbols only)
                is_spot_symbol = ":USDT" not in symbol and ":USD" not in symbol
                if is_spot_symbol:
                    verification = self.exchange.verify_spot_position(symbol, pos.qty, avg_cost)
                    if not verification.get('matches', True):
                        diff_pct = verification.get('difference_pct', 0)
                        verification_warnings.append(
                            f"⚠️ {symbol}: Qty mismatch ({diff_pct:+.2f}%)"
                        )
                
                # Format position info - PROFESSIONAL FORMAT (no HTML)
                pnl_sign = "+" if position_pnl >= 0 else ""
                pnl_emoji = "🟢" if position_pnl >= 0 else "🔴"
                
                # Calculate 24h change if available
                price_change_24h = ""
                if ticker:
                    change_pct = ticker.get('changePercentage', 0)
                    if change_pct:
                        change_sign = "+" if change_pct >= 0 else ""
                        price_change_24h = f" | 24h: {change_sign}{change_pct:.1f}%"
                
                # Clean professional format
                summary_lines.append(
                    f"{pnl_emoji} *{symbol}*\n"
                    f"    Qty: {pos.qty:.4f} | Avg: ${avg_cost:.4f} | Now: ${current_price:.4f}{price_change_24h}\n"
                    f"    Value: ${current_value:.2f} (Cost: ${cost_basis:.2f})\n"
                    f"    {pnl_emoji} P&L: {pnl_sign}${position_pnl:.2f} ({pnl_sign}{position_pnl_pct:.2f}%)\n"
                    f"    SL: ${pos.stop_loss_price:.4f} | TP: ${pos.take_profit_price:.4f}"
                )
            
            # Build summary message - PROFESSIONAL HEADER
            num_positions = len(summary_lines)
            if num_positions > 1:
                header = f"📊 *POSITION SUMMARY ({num_positions})*\n" + "─" * 40
            else:
                header = f"📈 *POSITION UPDATE*\n" + "─" * 40
            
            message_parts = [header, "", '\n\n'.join(summary_lines), ""]
            
            # Add verification warnings if any
            if verification_warnings:
                message_parts.append("⚠️ *Warnings:*")
                message_parts.append('\n'.join(verification_warnings))
                message_parts.append("")
            
            # Add totals - PROFESSIONAL FOOTER
            total_pnl_pct = (total_pnl / total_cost_basis * 100) if total_cost_basis > 0 else 0
            pnl_sign = "+" if total_pnl >= 0 else ""
            pnl_emoji = "🟢" if total_pnl >= 0 else "🔴"
            
            message_parts.extend([
                "─" * 40,
                f"💰 *Portfolio Value:* ${total_value:.2f} (Cost: ${total_cost_basis:.2f})",
                f"{pnl_emoji} *Total P&L:* {pnl_sign}${total_pnl:.2f} ({pnl_sign}{total_pnl_pct:.2f}%)",
                f"⏰ {time.strftime('%Y-%m-%d %H:%M:%S')}"
            ])
            
            message = '\n'.join(message_parts)
            
            # Send via Telegram with Markdown parsing
            if config.TELEGRAM_ENABLED:
                from gatebot.utils.notifications import telegram_notify
                success = telegram_notify(
                    config.TELEGRAM_BOT_TOKEN,
                    config.TELEGRAM_CHAT_ID,
                    "Position Summary",
                    message,
                    parse_mode="Markdown"  # Use Markdown instead of HTML
                )
                if success:
                    self._emit_log(f"📱 Telegram summary sent ({num_positions} positions)")
                    if verification_warnings:
                        self._emit_log(f"⚠️ Included {len(verification_warnings)} verification warning(s)")
                else:
                    self._emit_log("⚠️ Telegram summary failed")
            
            self._last_summary_time = now
            self._summary_sent = True
            
        except Exception as e:
            logger.error(f"Position summary error: {e}")
            self._emit_log(f"⚠️ Summary error: {e}")

    # ------------------------------------------------------------------ #
    # STRATEGY CYCLE
    # ------------------------------------------------------------------ #

    def _execute_cycle(self, cfg: BotConfig, strategy: BaseStrategy,
                       price_map: dict = None) -> None:
        """Execute one evaluation cycle for a symbol."""
        symbol = cfg.symbol

        self._emit_log(f"[BOT] Cycle: {symbol} | {cfg.strategy_name} | {cfg.timeframe}")

        # Check existing position first — use real-time price from batch ticker fetch
        if symbol in self._positions:
            pos = self._positions[symbol]
            current_price = (price_map or {}).get(symbol)
            if not current_price:
                # Fallback: individual ticker call
                try:
                    tick = self.exchange.fetch_ticker(symbol)
                    current_price = float(tick.get("last") or tick.get("close") or 0)
                except Exception:
                    current_price = 0.0
            if not current_price:
                logger.warning(f"_execute_cycle: no price for {symbol}, skipping exit check")
                return

            # ── Dust gate: drop unsellable positions immediately ──────────
            # For futures: use notional (already calculated with leverage)
            # For spot: qty * price is correct
            if current_price:
                if hasattr(pos, 'notional') and pos.notional > 0:
                    # Futures or spot with notional set - use notional value
                    position_value = pos.notional
                else:
                    # Fallback: calculate from qty (spot only)
                    position_value = pos.qty * current_price
                    
                if position_value < 2.0:
                    self._emit_log(
                        f"[DUST] {symbol}: ${position_value:.4f} (qty={pos.qty}, notional=${pos.notional if hasattr(pos, 'notional') else 'N/A'}) "
                        f"is below $2 — discarding slot"
                    )
                    del self._positions[symbol]
                    try:
                        self.gui_queue.put_nowait({
                            "type": "position_update",
                            "data": {"symbol": symbol, "closed": True},
                        })
                    except Exception:
                        pass
                    return
            # ─────────────────────────────────────────────────────────────

            self._emit_log(
                f"[POS] {symbol} {pos.side.upper()} @ ${pos.entry_price:.4f} | "
                f"PnL: {'+' if pos.pnl_usd >= 0 else ''}{pos.pnl_usd:.2f} USD"
            )
            self._check_exits(cfg, current_price)
            return

        # No open position — fetch OHLCV for strategy analysis
        df = self.exchange.fetch_ohlcv(symbol, cfg.timeframe, limit=300)

        if df is None or df.empty:
            self._emit_log(f"[WARN] No OHLCV data for {symbol} on {cfg.timeframe}")
            return

        if len(df) < 50:
            self._emit_log(f"[WARN] Insufficient data for {symbol}: {len(df)} candles (need 50+)")
            return

        # Check global position ceiling (include live exchange positions not in local dict)
        local_open = len(self._positions)
        try:
            live_positions = self.exchange.fetch_positions()
            live_count = len([p for p in live_positions if float(p.get("size", 0)) != 0])
        except Exception:
            live_count = 0
        total_open = max(local_open, live_count)
        if total_open >= self._global_max_positions:
            self._emit_log(f"[BOT] Global max reached ({total_open}/{self._global_max_positions}) — {symbol} skipped")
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

        # CRITICAL: Check if we already have an open position on Gate.io
        # This prevents re-entering when position exists but isn't in our local state
        try:
            if cfg.product_type == "spot":
                base = symbol.split("/")[0]
                balance = self.exchange.fetch_balance()
                base_qty = float((balance.get(base) or {}).get("free", 0) or 0)
                if base_qty > 0:
                    # Position exists in wallet but not tracked — recover it with SL/TP from config
                    try:
                        tick = self.exchange.fetch_ticker(symbol)
                        current_price = float(tick.get("last") or tick.get("close") or 0)
                    except Exception:
                        current_price = 0.0
                    if not current_price:
                        current_price = float(df["close"].iloc[-1])
                    notional = base_qty * current_price
                    # Skip dust (below $2) — unsellable, don't track
                    if notional < 2.0:
                        self._emit_log(f"[DUST] {symbol}: ${notional:.4f} balance ignored (< $2)")
                        return
                    entry_price = current_price  # best guess without trade history
                    sl_price = current_price * (1 - cfg.stop_loss_pct / 100)
                    tp_price = current_price * (1 + cfg.take_profit_pct / 100)
                    recovered_pos = Position(
                        symbol=symbol,
                        side="buy",
                        entry_price=entry_price,
                        qty=base_qty,
                        peak_price=current_price,
                        stop_loss_price=sl_price,
                        take_profit_price=tp_price,
                        leverage=1,
                        notional=notional,
                    )
                    self._positions[symbol] = recovered_pos
                    self._emit_log(
                        f"[RECOVER] {symbol}: Adopted {base_qty} {base} @ ${current_price:.4f} "
                        f"| SL:${sl_price:.4f} TP:${tp_price:.4f}"
                    )
                    self._emit_position_update(recovered_pos, current_price)
                    self._check_exits(cfg, current_price)
                    return
            else:
                gate_positions = self.exchange.fetch_positions()
                for gate_pos in gate_positions:
                    contract = gate_pos.get('contract', '').replace('_', '/')
                    if contract == symbol:
                        size = float(gate_pos.get('size', 0) or 0)
                        entry_price = float(gate_pos.get('entry_price', 0) or 0)
                        unrealised_pnl = float(gate_pos.get('unrealised_pnl', 0) or 0)
                        self._emit_log(f"[MONITOR] {symbol}: Already open on Gate.io - Size: {size}, Entry: ${entry_price:.4f}, PnL: ${unrealised_pnl:.4f}")
                        self._emit_log(f"[MONITOR] {symbol}: Just monitoring - NO NEW ENTRY")
                        return
        except Exception as e:
            logger.debug(f"Error checking Gate.io positions: {e}")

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

        # Place order (LIVE ONLY)
        params = {
            "clientOrderId": f"{symbol.replace('/', '').replace(':', '')}_{int(time.time())}",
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
        self._emit_position_update(pos, current_price)  # Show card immediately with SL/TP

        # Log entry
        lev_str = f" {cfg.leverage}x" if cfg.product_type != "spot" else ""
        msg = (f"🟢 ENTER {action.upper()} {qty:.6f} {symbol}{lev_str} "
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
        })
        self._notify(f"🟢 Entry: {symbol}", f"{action.upper()} @ ${current_price:.4f}")

    # ------------------------------------------------------------------ #
    # EXIT LOGIC
    # ------------------------------------------------------------------ #

    def _check_exits(self, cfg: BotConfig, current_price: float) -> None:
        """Check exit conditions for open position."""
        symbol = cfg.symbol
        pos = self._positions.get(symbol)
        if pos is None:
            return

        pos.update_pnl(current_price)

        # Update GUI with position info
        self._emit_position_update(pos, current_price)

        exit_reason = None
        exit_price = current_price

        # Log exit check (verbose for debugging)
        sl_status = "HIT" if pos.stop_loss_price and ((pos.side == "buy" and current_price <= pos.stop_loss_price) or (pos.side == "sell" and current_price >= pos.stop_loss_price)) else "ok"
        tp_status = "HIT" if pos.take_profit_price and ((pos.side == "buy" and current_price >= pos.take_profit_price) or (pos.side == "sell" and current_price <= pos.take_profit_price)) else "ok"
        self._emit_log(f"[EXIT CHECK] {symbol}: PnL=${pos.pnl_usd:.2f} ({pos.pnl_pct:.2f}%) | SL:${pos.stop_loss_price:.4f}[{sl_status}] TP:${pos.take_profit_price:.4f}[{tp_status}] @ ${current_price:.4f}")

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
            # CRITICAL: Verify position still exists on Gate.io before closing
            try:
                has_position = False
                if cfg.product_type == "spot":
                    base = symbol.split("/")[0]
                    balance = self.exchange.fetch_balance()
                    base_qty = float((balance.get(base) or {}).get("free", 0) or 0)
                    has_position = base_qty > 0
                else:
                    gate_positions = self.exchange.fetch_positions()
                    for gate_pos in gate_positions:
                        contract = gate_pos.get('contract', '').replace('_', '/')
                        if contract == symbol:
                            size = float(gate_pos.get('size', 0) or 0)
                            if size > 0:
                                has_position = True
                                break

                if not has_position:
                    logger.warning(f"_check_exits: No position for {symbol} on Gate.io - already closed?")
                    self._emit_log(f"[WARN] {symbol}: No position on Gate.io - removing from local state")
                    del self._positions[symbol]  # Remove from local state
                    return

            except Exception as e:
                logger.error(f"_check_exits: Error checking Gate.io positions: {e}")
                # Continue with close attempt - might work
            
            self._close_position(cfg, pos, exit_price, exit_reason)

    def _close_position(self, cfg: BotConfig, pos: Position,
                        exit_price: float, reason: str, qty_override: float = None) -> None:
        """Close position and record result."""
        # For spot: fetch actual free balance — fees are deducted in base token,
        # so pos.qty is often larger than what we actually hold.
        DUST_USD = 2.0  # positions below this value are unsellable dust — just discard

        if cfg.product_type == "spot" and qty_override is None:
            base = pos.symbol.split("/")[0]
            try:
                balance = self.exchange.fetch_balance()
                qty = float((balance.get(base) or {}).get("free", 0) or 0)
                if qty <= 0:
                    logger.warning(f"_close_position: No {base} free balance — already sold?")
                    del self._positions[pos.symbol]
                    self.gui_queue.put_nowait({"type": "position_update",
                                               "data": {"symbol": pos.symbol, "closed": True}})
                    return
            except Exception as e:
                logger.error(f"_close_position: Could not fetch balance for {base}: {e}")
                qty = pos.qty  # fall back to recorded qty

        # Dust check — if notional < $2, the order will always fail minimum size validation.
        # Discard the position and free the slot rather than looping forever.
        notional_check = qty * exit_price
        if notional_check < DUST_USD:
            self._emit_log(
                f"[DUST] {pos.symbol}: ${notional_check:.4f} is below ${DUST_USD} minimum — discarding"
            )
            del self._positions[pos.symbol]
            try:
                self.gui_queue.put_nowait({"type": "position_update",
                                           "data": {"symbol": pos.symbol, "closed": True}})
            except Exception:
                pass
            return
        else:
            qty = qty_override if qty_override is not None else pos.qty

        # Calculate final PnL
        sign = 1 if pos.side == "buy" else -1
        pnl_pct = sign * (exit_price - pos.entry_price) / pos.entry_price * 100.0
        pnl_usd = pnl_pct / 100.0 * pos.notional

        # Close on exchange (LIVE ONLY)
        close_side = "sell" if pos.side == "buy" else "buy"

        params = {
            "clientOrderId": f"{pos.symbol.replace('/', '').replace(':', '').replace(':', '')}_close_{int(time.time())}",
        }

        # Only add reduceOnly for futures
        if hasattr(cfg, 'product_type') and cfg.product_type != 'spot':
            params["reduceOnly"] = True

        logger.info(f"[FORCE SELL] Placing market {close_side} order for {qty} {pos.symbol}")
        result = self.exchange.place_order(pos.symbol, close_side, "market", qty, params=params)

        if not result:
            logger.error("[FORCE SELL] Order failed! Keeping position open to retry next cycle.")
            self._emit_log(f"[SELL FAILED] {pos.symbol}: order rejected — will retry next cycle")
            return  # Do NOT remove position or record stats — sell didn't happen

        logger.info(f"[FORCE SELL] Order placed: {result.get('id', 'N/A')}")

        # Update stats only after confirmed sell
        self._total_pnl += pnl_usd
        if pnl_usd > 0:
            self._win_count += 1
        else:
            self._loss_count += 1

        # Record close time for cooldown
        self._last_close_time[pos.symbol] = time.time()

        # Remove position
        del self._positions[pos.symbol]

        # Fire rescan callback so the auto-bot can fill the open slot
        if self._rescan_callback:
            try:
                self.gui_queue.put_nowait({
                    "type": "scanner_trigger",
                    "data": {
                        "reason": f"{pos.symbol} [{reason}]",
                        "open_count": len(self._positions),
                        "global_max": self._global_max_positions,
                    }
                })
            except Exception:
                pass
            threading.Thread(
                target=self._rescan_callback,
                daemon=True,
                name="RescanOnClose",
            ).start()

        # Log exit
        sign_str = "+" if pnl_usd >= 0 else ""
        emoji = "💰" if pnl_usd > 0 else ("💔" if pnl_usd < 0 else "😐")
        msg = (f"{emoji} EXIT {pos.symbol} [{reason}] @ ${exit_price:.4f} | "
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
        min_cost = market_info.get("min_cost") or 1.0
        min_amount = market_info.get("min_amount") or 0.0

        # Ensure minimum order size
        if notional < min_cost:
            self._emit_log(f"⚠️ {cfg.symbol}: Notional ${notional:.2f} < min ${min_cost}")
            if available >= min_cost:
                notional = min_cost
            else:
                return 0.0, 0.0

        # Calculate quantity
        qty = notional / current_price

        # For futures: convert to integer contract count
        is_futures = ":USDT" in cfg.symbol or ":USD" in cfg.symbol
        if is_futures:
            contract_size = self.exchange.get_market_info(cfg.symbol).get("contract_size") or 1.0
            qty = max(1, int(qty / contract_size))
            notional = qty * contract_size * current_price

        # Ensure minimum amount
        if qty < min_amount:
            self._emit_log(f"⚠️ {cfg.symbol}: Qty {qty} < min {min_amount}")
            return 0.0, 0.0

        if not is_futures:
            notional = qty * current_price

        # Apply leverage for futures
        if is_futures and cfg.use_leverage:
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

    def _emit_position_update(self, pos: Position, current_price: float = None) -> None:
        try:
            logger.debug(
                f"[EMIT] {pos.symbol}: entry={pos.entry_price}, sl={pos.stop_loss_price}, tp={pos.take_profit_price}"
            )
            self.gui_queue.put_nowait({
                "type": "position_update",
                "data": {
                    "symbol": pos.symbol,
                    "side": pos.side,
                    "qty": pos.qty,
                    "notional": pos.notional,
                    "entry": pos.entry_price,
                    "current": current_price if current_price is not None else pos.entry_price,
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
