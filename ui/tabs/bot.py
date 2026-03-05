"""
gatebot/ui/tabs/bot.py
Retro terminal — simplified single-pair bot control + smart AI suggestions.
"""

import queue
import threading
import logging
import tkinter as tk
from tkinter import ttk

from gatebot.exchange.wrapper import ExchangeWrapper
from gatebot.trading.engine import BotEngine, BotConfig
from gatebot.ui.style import (
    BG, BG_PANEL, BG_INPUT, GREEN_HI, GREEN_MID, GREEN_DIM,
    RED_HI, YELLOW_HI, WHITE_DIM, FONT_BODY, FONT_SMALL, FONT_MONO,
)
from gatebot.config import DEFAULT_PAIRS, TIMEFRAMES, STRATEGIES
from gatebot.state import AppState

SPOT_PAIRS = DEFAULT_PAIRS   # all pairs including leveraged tokens (3L/3S/5L/5S)

logger = logging.getLogger("gatebot.bot_tab")


class BotTab:
    """Single-pair bot configuration, smart suggestions, and control."""

    def __init__(self, parent: ttk.Notebook, exchange: ExchangeWrapper, gui_queue: queue.Queue, app_state: AppState = None) -> None:
        self.exchange = exchange
        self.gui_queue = gui_queue
        self.app_state = app_state
        self.frame = ttk.Frame(parent)
        self._engine: BotEngine = None
        self._suggest_data: dict = {}   # latest suggestion from market analysis
        
        # Register for pair change notifications
        if app_state:
            app_state.on_pair_change(self._on_pair_changed_external)
        
        self._build()

    # ------------------------------------------------------------------ #
    # BUILD UI
    # ------------------------------------------------------------------ #

    def _build(self) -> None:
        outer = tk.Frame(self.frame, bg=BG)
        outer.pack(fill="both", expand=True, padx=20, pady=12)

        # ── Smart Suggestions ─────────────────────────────────────────
        self._build_suggest_panel(outer)

        # ── Section header ────────────────────────────────────────────
        tk.Label(
            outer, text="━━━━━━━━━━  BOT CONFIGURATION  ━━━━━━━━━━",
            fg=GREEN_MID, bg=BG, font=("Courier", 10, "bold")
        ).pack(pady=(10, 8))

        # ── Config panel ──────────────────────────────────────────────
        cfg_frame = tk.Frame(outer, bg=BG_PANEL,
                             highlightbackground=GREEN_DIM, highlightthickness=1)
        cfg_frame.pack(fill="x", pady=(0, 10))

        self._add_field(cfg_frame, "PAIR:",        self._build_pair_row)
        self._add_field(cfg_frame, "STRATEGY:",    self._build_strategy_row)
        self._add_field(cfg_frame, "TIMEFRAME:",   self._build_timeframe_row)
        self._add_field(cfg_frame, "AMOUNT (USD):", self._build_amount_row)
        self._add_field(cfg_frame, "STOP LOSS %:", self._build_sl_row)
        self._add_field(cfg_frame, "TAKE PROFIT %:", self._build_tp_row)
        self._add_field(cfg_frame, "DRY RUN:",     self._build_dryrun_row)

        # ── Start / Stop buttons ──────────────────────────────────────
        btn_row = tk.Frame(outer, bg=BG)
        btn_row.pack(pady=8)

        self._start_btn = tk.Button(
            btn_row, text="[ ▶  START BOT ]",
            fg=GREEN_HI, bg=BG_PANEL,
            activebackground=GREEN_DIM, activeforeground=GREEN_HI,
            font=("Courier", 12, "bold"), relief="flat", bd=1,
            highlightbackground=GREEN_MID, highlightthickness=1,
            padx=16, pady=8, command=self.start_bot,
        )
        self._start_btn.pack(side="left", padx=10)

        self._stop_btn = tk.Button(
            btn_row, text="[ ■  STOP BOT ]",
            fg=RED_HI, bg=BG_PANEL,
            activebackground="#1a0000", activeforeground=RED_HI,
            font=("Courier", 12, "bold"), relief="flat", bd=1,
            highlightbackground="#550000", highlightthickness=1,
            padx=16, pady=8, command=self.stop_bot, state="disabled",
        )
        self._stop_btn.pack(side="left", padx=10)

        # ── Bot status ────────────────────────────────────────────────
        self._bot_status_lbl = tk.Label(
            outer, text="■ BOT IDLE",
            fg=GREEN_DIM, bg=BG, font=("Courier", 11, "bold")
        )
        self._bot_status_lbl.pack(pady=4)

        # ── Active position panel ─────────────────────────────────────
        tk.Label(
            outer, text="━━━━━━━━━━  ACTIVE POSITION  ━━━━━━━━━━",
            fg=GREEN_MID, bg=BG, font=("Courier", 10, "bold")
        ).pack(pady=(10, 6))

        pos_frame = tk.Frame(outer, bg=BG_PANEL,
                             highlightbackground=GREEN_DIM, highlightthickness=1)
        pos_frame.pack(fill="x")

        # Position data grid (left side)
        pos_info = tk.Frame(pos_frame, bg=BG_PANEL)
        pos_info.pack(side="left", fill="both", expand=True, padx=12, pady=10)

        self._pos_lbl = tk.Label(
            pos_info, text="  NO ACTIVE POSITION",
            fg=GREEN_DIM, bg=BG_PANEL, font=FONT_MONO,
            justify="left", anchor="w"
        )
        self._pos_lbl.pack(fill="x")

        # Stats row: current price | PnL | SL | TP
        stats_row = tk.Frame(pos_info, bg=BG_PANEL)
        stats_row.pack(fill="x", pady=(4, 0))

        def _pos_stat(parent, label, color=WHITE_DIM):
            f = tk.Frame(parent, bg=BG_PANEL)
            f.pack(side="left", padx=(0, 18))
            tk.Label(f, text=label, fg=GREEN_DIM, bg=BG_PANEL, font=("Courier", 8)).pack()
            lbl = tk.Label(f, text="--", fg=color, bg=BG_PANEL, font=("Courier", 10, "bold"))
            lbl.pack()
            return lbl

        self._pos_cur_lbl  = _pos_stat(stats_row, "CURRENT")
        self._pos_pnl_lbl  = _pos_stat(stats_row, "P&L")
        self._pos_pnlp_lbl = _pos_stat(stats_row, "P&L %")
        self._pos_sl_lbl   = _pos_stat(stats_row, "STOP LOSS",   RED_HI)
        self._pos_tp_lbl   = _pos_stat(stats_row, "TAKE PROFIT", GREEN_HI)

        # PnL bar
        self._pnl_bar_lbl = tk.Label(
            pos_info, text="", fg=GREEN_DIM, bg=BG_PANEL,
            font=("Courier", 8), anchor="w"
        )
        self._pnl_bar_lbl.pack(fill="x", pady=(3, 0))

        # Force sell button (right side)
        self._force_sell_btn = tk.Button(
            pos_frame, text="[ ✕ FORCE\n    SELL ]",
            fg=RED_HI, bg="#1a0000",
            activebackground="#330000", activeforeground=RED_HI,
            font=("Courier", 10, "bold"), relief="flat", bd=1,
            highlightbackground="#550000", highlightthickness=1,
            padx=10, pady=6, command=self._force_sell,
            state="disabled",
        )
        self._force_sell_btn.pack(side="right", padx=10, pady=8)

        # Internal position state for WebSocket-driven updates
        self._pos_data: dict = {}

    # ------------------------------------------------------------------ #
    # SMART SUGGESTIONS PANEL
    # ------------------------------------------------------------------ #

    def _build_suggest_panel(self, parent: tk.Frame) -> None:
        tk.Label(
            parent, text="━━━━━━━━━━  SMART SUGGESTIONS  ━━━━━━━━━━",
            fg=YELLOW_HI, bg=BG, font=("Courier", 10, "bold")
        ).pack(pady=(0, 6))

        sug_frame = tk.Frame(parent, bg=BG_PANEL,
                             highlightbackground=YELLOW_HI, highlightthickness=1)
        sug_frame.pack(fill="x", pady=(0, 4))

        # Inner layout: two columns
        left  = tk.Frame(sug_frame, bg=BG_PANEL)
        right = tk.Frame(sug_frame, bg=BG_PANEL)
        left.pack(side="left", fill="both", expand=True, padx=12, pady=8)
        right.pack(side="right", padx=12, pady=8)

        # Strategy suggestion
        row1 = tk.Frame(left, bg=BG_PANEL)
        row1.pack(fill="x", pady=2)
        tk.Label(row1, text="BEST STRATEGY:", fg=GREEN_DIM, bg=BG_PANEL,
                 font=FONT_SMALL, width=16, anchor="w").pack(side="left")
        self._sug_strategy = tk.Label(row1, text="—  (waiting for data)",
                                      fg=YELLOW_HI, bg=BG_PANEL, font=FONT_MONO)
        self._sug_strategy.pack(side="left")

        # Suggested SL
        row2 = tk.Frame(left, bg=BG_PANEL)
        row2.pack(fill="x", pady=2)
        tk.Label(row2, text="SUGGESTED SL:", fg=GREEN_DIM, bg=BG_PANEL,
                 font=FONT_SMALL, width=16, anchor="w").pack(side="left")
        self._sug_sl = tk.Label(row2, text="—", fg=RED_HI, bg=BG_PANEL, font=FONT_MONO)
        self._sug_sl.pack(side="left")

        # Suggested TP
        row3 = tk.Frame(left, bg=BG_PANEL)
        row3.pack(fill="x", pady=2)
        tk.Label(row3, text="SUGGESTED TP:", fg=GREEN_DIM, bg=BG_PANEL,
                 font=FONT_SMALL, width=16, anchor="w").pack(side="left")
        self._sug_tp = tk.Label(row3, text="—", fg=GREEN_HI, bg=BG_PANEL, font=FONT_MONO)
        self._sug_tp.pack(side="left")

        # Trend / market condition
        row4 = tk.Frame(left, bg=BG_PANEL)
        row4.pack(fill="x", pady=2)
        tk.Label(row4, text="MARKET:", fg=GREEN_DIM, bg=BG_PANEL,
                 font=FONT_SMALL, width=16, anchor="w").pack(side="left")
        self._sug_market = tk.Label(row4, text="—", fg=GREEN_MID, bg=BG_PANEL, font=FONT_MONO)
        self._sug_market.pack(side="left")

        # Apply button
        self._apply_btn = tk.Button(
            right, text="[ ↓ APPLY ]",
            fg=YELLOW_HI, bg=BG_PANEL,
            activebackground=GREEN_DIM, activeforeground=YELLOW_HI,
            font=("Courier", 10, "bold"), relief="flat", bd=1,
            highlightbackground=YELLOW_HI, highlightthickness=1,
            padx=10, pady=6, command=self._apply_suggestion,
            state="disabled",
        )
        self._apply_btn.pack()

    # ------------------------------------------------------------------ #
    # FIELD BUILDERS
    # ------------------------------------------------------------------ #

    def _add_field(self, parent: tk.Frame, label: str, builder_fn) -> None:
        row = tk.Frame(parent, bg=BG_PANEL)
        row.pack(fill="x", padx=12, pady=4)
        tk.Label(
            row, text=label, fg=GREEN_MID, bg=BG_PANEL,
            font=FONT_SMALL, width=16, anchor="w"
        ).pack(side="left")
        builder_fn(row)

    def _build_pair_row(self, parent: tk.Frame) -> None:
        # Initialize from app_state if available
        initial_pair = self.app_state.current_pair if self.app_state else "BTC/USDT"
        self._pair_var = tk.StringVar(value=initial_pair)
        
        pair_cb = ttk.Combobox(
            parent, textvariable=self._pair_var,
            values=SPOT_PAIRS, state="readonly", width=18
        )
        pair_cb.pack(side="left")
        pair_cb.bind("<<ComboboxSelected>>", self._on_pair_change)
    
    def _on_pair_change(self, event=None):
        """Sync pair change with app_state."""
        new_pair = self._pair_var.get()
        if self.app_state:
            self.app_state.current_pair = new_pair
    
    def _on_pair_changed_external(self, pair: str):
        """Called when pair changes from another tab."""
        if self._pair_var and self._pair_var.get() != pair:
            self._pair_var.set(pair)

    def _build_strategy_row(self, parent: tk.Frame) -> None:
        self._strategy_var = tk.StringVar(value="Supertrend")
        ttk.Combobox(
            parent, textvariable=self._strategy_var,
            values=STRATEGIES, state="readonly", width=20
        ).pack(side="left")
        self._strategy_hint = tk.Label(parent, text="  ★ Supertrend best for crypto trends",
                 fg=GREEN_DIM, bg=BG_PANEL, font=FONT_SMALL)
        self._strategy_hint.pack(side="left")

    def _build_timeframe_row(self, parent: tk.Frame) -> None:
        self._tf_var = tk.StringVar(value="5m")
        ttk.Combobox(
            parent, textvariable=self._tf_var,
            values=TIMEFRAMES, state="readonly", width=8
        ).pack(side="left")

    def _build_amount_row(self, parent: tk.Frame) -> None:
        self._amount_var = tk.StringVar(value="5.0")
        tk.Entry(
            parent, textvariable=self._amount_var, width=10,
            bg=BG_INPUT, fg=GREEN_HI, insertbackground=GREEN_HI,
            font=FONT_MONO, relief="flat", bd=1,
            highlightbackground=GREEN_DIM, highlightcolor=GREEN_MID, highlightthickness=1
        ).pack(side="left")
        tk.Label(parent, text="  USD per trade", fg=GREEN_DIM, bg=BG_PANEL, font=FONT_SMALL).pack(side="left")

    def _build_sl_row(self, parent: tk.Frame) -> None:
        self._sl_var = tk.StringVar(value="2.0")
        tk.Entry(
            parent, textvariable=self._sl_var, width=8,
            bg=BG_INPUT, fg=RED_HI, insertbackground=RED_HI,
            font=FONT_MONO, relief="flat", bd=1,
            highlightbackground=GREEN_DIM, highlightcolor=GREEN_MID, highlightthickness=1
        ).pack(side="left")
        tk.Label(parent, text="  %  (e.g. 2.0)", fg=GREEN_DIM, bg=BG_PANEL, font=FONT_SMALL).pack(side="left")

    def _build_tp_row(self, parent: tk.Frame) -> None:
        self._tp_var = tk.StringVar(value="4.0")
        tk.Entry(
            parent, textvariable=self._tp_var, width=8,
            bg=BG_INPUT, fg=GREEN_HI, insertbackground=GREEN_HI,
            font=FONT_MONO, relief="flat", bd=1,
            highlightbackground=GREEN_DIM, highlightcolor=GREEN_MID, highlightthickness=1
        ).pack(side="left")
        tk.Label(parent, text="  %  (e.g. 4.0)", fg=GREEN_DIM, bg=BG_PANEL, font=FONT_SMALL).pack(side="left")

    def _build_dryrun_row(self, parent: tk.Frame) -> None:
        self._dryrun_var = tk.BooleanVar(value=True)
        tk.Checkbutton(
            parent, text="Paper trading (no real orders)", variable=self._dryrun_var,
            fg=GREEN_HI, bg=BG_PANEL, selectcolor=BG_INPUT,
            activebackground=BG_PANEL, activeforeground=GREEN_HI, font=FONT_BODY,
        ).pack(side="left")

    # ------------------------------------------------------------------ #
    # SMART SUGGESTIONS LOGIC
    # ------------------------------------------------------------------ #

    def on_market_update(self, data: dict) -> None:
        """
        Receives full market_update from app.py dispatcher.
        Computes the best strategy + ATR-based SL/TP and updates the suggestion panel.
        Uses real OHLCV data and real strategy signals — no mock data.
        """
        signals        = data.get("signals", {})         # {name: "buy"/"sell"/None}
        signal_details = data.get("signal_details", {})  # {name: {action, atr_stop, confidence}}
        ticker         = data.get("ticker", {})
        ohlcv          = data.get("ohlcv")

        if not signals or not signal_details:
            return

        current_price = ticker.get("last", 0) or 0

        # Count buy/sell votes with confidence weighting
        buy_cands  = []   # (confidence, name, atr_stop)
        sell_cands = []

        for name, detail in signal_details.items():
            action = detail.get("action")
            conf   = detail.get("confidence", 0.5) or 0.5
            atr    = detail.get("atr_stop")
            if action == "buy":
                buy_cands.append((conf, name, atr))
            elif action == "sell":
                sell_cands.append((conf, name, atr))

        n_buy  = len(buy_cands)
        n_sell = len(sell_cands)
        total  = len(signals)

        # Determine dominant direction
        if n_buy == 0 and n_sell == 0:
            self._sug_strategy.config(text="— No clear signal yet", fg=GREEN_DIM)
            self._sug_sl.config(text="—")
            self._sug_tp.config(text="—")
            self._sug_market.config(text="WAIT — no consensus", fg=GREEN_DIM)
            return

        if n_buy >= n_sell:
            direction = "BUY"
            cands = sorted(buy_cands, reverse=True)    # highest confidence first
            dir_color = GREEN_HI
        else:
            direction = "SELL"
            cands = sorted(sell_cands, reverse=True)
            dir_color = RED_HI

        # Best strategy = highest confidence in the dominant direction
        best_conf, best_name, best_atr = cands[0]
        agreement_pct = int(max(n_buy, n_sell) / total * 100)

        # ATR-based SL/TP — prefer best strategy's ATR, fallback to average
        atrs = [a for _, _, a in cands if a and a > 0]
        if not atrs and ohlcv is not None and not ohlcv.empty and current_price > 0:
            # Compute ATR directly from OHLCV if strategies didn't return one
            try:
                from gatebot import indicators as ind
                atr_series = ind.atr(ohlcv["high"], ohlcv["low"], ohlcv["close"], 14)
                atrs = [float(atr_series.iloc[-1])]
            except Exception:
                pass

        sl_pct = tp_pct = None
        if atrs and current_price > 0:
            avg_atr = sum(atrs) / len(atrs)
            # SL = 1.5× ATR as % of price, TP = 3× ATR (1:2 R/R)
            sl_pct = round(avg_atr * 1.5 / current_price * 100, 2)
            tp_pct = round(avg_atr * 3.0 / current_price * 100, 2)
            # Clamp to sensible range
            sl_pct = max(0.5, min(sl_pct, 8.0))
            tp_pct = max(1.0, min(tp_pct, 20.0))

        # Market condition description
        if agreement_pct >= 70:
            market_desc = f"STRONG {direction} — {agreement_pct}% agree"
        elif agreement_pct >= 45:
            market_desc = f"MODERATE {direction} — {agreement_pct}% agree"
        else:
            market_desc = f"WEAK {direction} — mixed signals"

        # Trend type hint
        trend_strats  = {"Supertrend", "EMA Ribbon", "Hull MA", "MA Crossover"}
        range_strats  = {"RSI Oscillator", "Bollinger Bands", "Mean Reversion", "VWAP Bands"}
        trend_votes   = sum(1 for s, d in signal_details.items()
                            if s in trend_strats and d.get("action") == direction.lower())
        range_votes   = sum(1 for s, d in signal_details.items()
                            if s in range_strats and d.get("action") == direction.lower())

        if trend_votes >= 2:
            regime = "TRENDING"
        elif range_votes >= 2:
            regime = "RANGING"
        else:
            regime = "MIXED"

        # Strategy hint text
        if regime == "TRENDING":
            hint = f"  ★ Supertrend/EMA Ribbon best for trending market"
        elif regime == "RANGING":
            hint = f"  ★ RSI/Bollinger best for ranging market"
        else:
            hint = f"  ★ STC (Schaff) handles mixed conditions well"

        # Store for Apply button
        self._suggest_data = {
            "strategy": best_name,
            "sl_pct":   sl_pct,
            "tp_pct":   tp_pct,
        }

        # Update display
        conf_bar = "█" * int(best_conf * 10) + "░" * (10 - int(best_conf * 10))
        self._sug_strategy.config(
            text=f"▶ {best_name}  [{conf_bar}] {best_conf:.0%} conf",
            fg=dir_color
        )
        self._sug_sl.config(
            text=f"{sl_pct:.2f}%  (ATR-based)" if sl_pct else "—",
            fg=RED_HI
        )
        self._sug_tp.config(
            text=f"{tp_pct:.2f}%  (2:1 R/R)" if tp_pct else "—",
            fg=GREEN_HI
        )
        self._sug_market.config(text=f"{market_desc}  |  {regime}", fg=dir_color)
        try:
            self._strategy_hint.config(text=hint)
        except Exception:
            pass
        self._apply_btn.config(state="normal")

    def _apply_suggestion(self) -> None:
        """Fill bot config fields from the smart suggestion."""
        d = self._suggest_data
        if not d:
            return
        if d.get("strategy"):
            self._strategy_var.set(d["strategy"])
        if d.get("sl_pct") is not None:
            self._sl_var.set(str(d["sl_pct"]))
        if d.get("tp_pct") is not None:
            self._tp_var.set(str(d["tp_pct"]))
        self.gui_queue.put_nowait({
            "type": "log",
            "data": f"[SUGGEST] Applied: {d.get('strategy')} | SL:{d.get('sl_pct')}% TP:{d.get('tp_pct')}%"
        })

    # ------------------------------------------------------------------ #
    # BOT CONTROL
    # ------------------------------------------------------------------ #

    def start_bot(self) -> None:
        if not self.exchange.is_connected:
            self._bot_status_lbl.config(text="✗ NOT CONNECTED — go to AUTH tab", fg=RED_HI)
            return

        try:
            amount = float(self._amount_var.get())
            sl_pct = float(self._sl_var.get())
            tp_pct = float(self._tp_var.get())
        except ValueError:
            self._bot_status_lbl.config(text="✗ Invalid amount / SL / TP values", fg=RED_HI)
            return

        cfg = BotConfig(
            symbol=self._pair_var.get(),
            strategy_name=self._strategy_var.get(),
            timeframe=self._tf_var.get(),
            dry_run=self._dryrun_var.get(),
            position_size_usd=amount,
            use_fixed_usd=True,
            stop_loss_pct=sl_pct,
            take_profit_pct=tp_pct,
            trailing_stop=True,
            trailing_pct=min(sl_pct * 0.75, 1.5),
            max_trades=1,
            min_confidence=0.6,
            interval=10,   # evaluate every 10s — fast signal reaction
        )

        self._engine = BotEngine(self.exchange, self.gui_queue)
        self._engine.configure([cfg])
        self._engine.start()

        mode = "DRY RUN" if cfg.dry_run else "LIVE"
        self._bot_status_lbl.config(
            text=f"▶ BOT RUNNING — {cfg.symbol} / {cfg.strategy_name} / {mode}",
            fg=GREEN_HI
        )
        self._start_btn.config(state="disabled")
        self._stop_btn.config(state="normal")

        self.gui_queue.put_nowait({
            "type": "log",
            "data": f"Bot started: {cfg.symbol} | {cfg.strategy_name} | {cfg.timeframe} | ${amount} | SL:{sl_pct}% TP:{tp_pct}% | {mode}"
        })
        
        # Save current config to app_state for recovery
        if self.app_state:
            self.app_state._last_bot_config = {
                "symbol": cfg.symbol,
                "strategy": cfg.strategy_name,
                "timeframe": cfg.timeframe,
                "amount": amount,
                "sl_pct": sl_pct,
                "tp_pct": tp_pct,
                "dry_run": cfg.dry_run
            }

    def stop_bot(self) -> None:
        if self._engine:
            self._engine.stop()
            self._engine = None
        self._pos_data = {}
        self._bot_status_lbl.config(text="■ BOT STOPPED", fg=GREEN_MID)
        self._start_btn.config(state="normal")
        self._stop_btn.config(state="disabled")
        self._force_sell_btn.config(state="disabled")
        self._pos_lbl.config(text="  NO ACTIVE POSITION", fg=GREEN_DIM)
        for lbl in (self._pos_cur_lbl, self._pos_pnl_lbl, self._pos_pnlp_lbl):
            lbl.config(text="--", fg=WHITE_DIM)
        self._pos_sl_lbl.config(text="--")
        self._pos_tp_lbl.config(text="--")
        self._pnl_bar_lbl.config(text="")

    def _force_sell(self) -> None:
        """Manually close the active position at market price."""
        if not self._engine:
            return
        
        # Get the symbol from the active position, not the pair selector
        if self._pos_data:
            symbol = self._pos_data.get("symbol", self._pair_var.get())
        else:
            symbol = self._pair_var.get()
            
        self._force_sell_btn.config(state="disabled", text="[ ⏳ CLOSING... ]")
        threading.Thread(target=self._do_force_sell, args=(symbol,), daemon=True).start()

    def _do_force_sell(self, symbol: str) -> None:
        try:
            self._engine.force_close(symbol)
            self.gui_queue.put_nowait({
                "type": "log",
                "data": f"[MANUAL] Force-closed position: {symbol}"
            })
        except Exception as e:
            self.gui_queue.put_nowait({
                "type": "log",
                "data": f"[ERROR] Force sell failed: {e}"
            })
        finally:
            # Reset button on main thread
            self.frame.after(0, lambda: self._force_sell_btn.config(
                text="[ ✕ FORCE\n    SELL ]", state="disabled"
            ))

    def on_position_update(self, data: dict) -> None:
        """Called from main thread when bot reports a position update."""
        if data.get("closed", False):
            self._pos_data = {}
            self._pos_lbl.config(text="  NO ACTIVE POSITION", fg=GREEN_DIM)
            self._pos_cur_lbl.config(text="--", fg=WHITE_DIM)
            self._pos_pnl_lbl.config(text="--", fg=WHITE_DIM)
            self._pos_pnlp_lbl.config(text="--", fg=WHITE_DIM)
            self._pos_sl_lbl.config(text="--")
            self._pos_tp_lbl.config(text="--")
            self._pnl_bar_lbl.config(text="")
            self._force_sell_btn.config(state="disabled")
            
            # Remove from app_state
            if self.app_state:
                symbol = self._pair_var.get()
                self.app_state.remove_position(symbol)
            return

        self._pos_data = data
        self._refresh_position_display(data.get("current") or data.get("entry", 0))
        self._force_sell_btn.config(state="normal")
        
        # Save to app_state for persistence
        if self.app_state:
            symbol = data.get("symbol", self._pair_var.get())
            self.app_state.add_position(symbol, data)

    def on_ticker_update(self, data: dict) -> None:
        """WebSocket price tick — update position P&L in real-time and check SL/TP."""
        if not self._pos_data:
            return
            
        ticker = data.get("ticker", {})
        pair   = data.get("pair", "")
        
        # More lenient pair comparison
        pos_symbol = self._pos_data.get("symbol", "")
        pos_symbol_normalized = pos_symbol.replace("/", "").replace("_", "")
        pair_normalized = pair.replace("/", "").replace("_", "")
        
        if pair_normalized != pos_symbol_normalized:
            return
            
        price = ticker.get("last") or 0
        if not price:
            return
        
        # Debug logging
        import logging
        logger = logging.getLogger("gatebot.bot")
        logger.debug(f"Bot tab ticker update: {pair} @ ${price} | Position: {pos_symbol}")
        
        self._refresh_position_display(float(price))
        self._check_ws_sl_tp(float(price))

    def _refresh_position_display(self, current_price: float) -> None:
        """Recompute and render position stats from current_price."""
        d = self._pos_data
        if not d:
            return
        sym   = d.get("symbol", "")
        side  = d.get("side", "").upper()
        entry = d.get("entry", 0) or 0
        qty   = d.get("qty", 0) or 0
        sl    = d.get("sl_price")
        tp    = d.get("tp_price")

        # Recalculate P&L from live price
        if entry and current_price:
            sign_mult = 1 if side == "BUY" else -1
            pnl_pct = sign_mult * (current_price - entry) / entry * 100
            pnl_usd = pnl_pct / 100 * (entry * qty)
        else:
            pnl_pct = d.get("pnl_pct", 0) or 0
            pnl_usd = d.get("pnl_usd", 0) or 0

        color = GREEN_HI if pnl_usd >= 0 else RED_HI
        sign  = "+" if pnl_usd >= 0 else ""

        # Header label
        self._pos_lbl.config(
            text=f"  ◈ {side}  {sym}   Entry: ${entry:,.4f}   Qty: {qty:.6f}",
            fg=GREEN_HI if side == "BUY" else RED_HI
        )

        # Stat boxes
        self._pos_cur_lbl.config(text=f"${current_price:,.4f}", fg=WHITE_DIM)
        self._pos_pnl_lbl.config(text=f"{sign}${pnl_usd:.3f}", fg=color)
        self._pos_pnlp_lbl.config(text=f"{sign}{pnl_pct:.2f}%", fg=color)
        self._pos_sl_lbl.config(text=f"${sl:,.4f}" if sl else "--")
        self._pos_tp_lbl.config(text=f"${tp:,.4f}" if tp else "--")

        # P&L progress bar (range: -SL% to +TP%)
        sl_pct = abs((sl - entry) / entry * 100) if sl and entry else 2.0
        tp_pct = abs((tp - entry) / entry * 100) if tp and entry else 4.0
        total_range = sl_pct + tp_pct
        progress = (pnl_pct + sl_pct) / total_range if total_range else 0.5
        progress = max(0.0, min(1.0, progress))
        filled  = int(progress * 20)
        bar_fg  = GREEN_HI if pnl_usd >= 0 else RED_HI
        bar_str = "█" * filled + "░" * (20 - filled)
        self._pnl_bar_lbl.config(
            text=f"  SL ┤{bar_str}├ TP   [{sign}{pnl_pct:.2f}%]",
            fg=bar_fg
        )

    def _check_ws_sl_tp(self, price: float) -> None:
        """Instantly trigger force-close if WebSocket price hits SL or TP."""
        if not self._engine or not self._pos_data:
            return
        d    = self._pos_data
        side = d.get("side", "").upper()
        sl   = d.get("sl_price")
        tp   = d.get("tp_price")
        sym  = d.get("symbol", "")
        if not sym:
            return

        hit = None
        if sl and side == "BUY"  and price <= sl: hit = "SL"
        if tp and side == "BUY"  and price >= tp: hit = "TP"
        if sl and side == "SELL" and price >= sl: hit = "SL"
        if tp and side == "SELL" and price <= tp: hit = "TP"

        if hit:
            logger.info(f"[WS] {hit} triggered for {sym} @ ${price:.4f} — force closing")
            self._pos_data = {}   # clear immediately to avoid double-trigger
            threading.Thread(target=self._do_force_sell, args=(sym,), daemon=True).start()
