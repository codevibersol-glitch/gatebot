"""
gatebot/ui/tabs/market.py
Retro terminal — Market chart, price ticker, strategy signals.

Auto-refresh:
  - Ticker (price/bid/ask)  : every 5 seconds  (1 API call)
  - OHLCV + chart + signals : every 30 seconds (1 API call + local compute)
"""

import queue
import threading
import logging
import tkinter as tk
from tkinter import ttk
from datetime import datetime

import pandas as pd

from gatebot.exchange.wrapper import ExchangeWrapper
from gatebot.trading.strategies import get_strategy, strategy_names, STRATEGY_PARAMS
from gatebot.ui.style import (
    BG, BG_PANEL, BG_INPUT, GREEN_HI, GREEN_MID, GREEN_DIM,
    RED_HI, YELLOW_HI, WHITE_DIM, FONT_BODY, FONT_SMALL, FONT_LARGE, FONT_MONO,
    CHART_BG, CHART_GRID, CANDLE_BULL, CANDLE_BEAR, CHART_LINE,
)
from gatebot.config import DEFAULT_PAIRS, TIMEFRAMES
from gatebot.utils.websocket_stream import GateIOWebSocket
from gatebot.state import AppState

logger = logging.getLogger("gatebot.market_tab")

TICKER_INTERVAL_MS = 3_000    # 3 s  — REST ticker fallback (if WS fails)
FULL_INTERVAL_MS   = 10_000   # 10 s — OHLCV chart + strategy signals

# Matplotlib import (graceful fallback)
try:
    import matplotlib
    matplotlib.use("TkAgg")
    from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg
    from matplotlib.figure import Figure
    MPL_OK = True
except ImportError:
    MPL_OK = False


class MarketTab:
    """Market data tab: candlestick chart + strategy signal panel."""

    def __init__(self, parent: ttk.Notebook, exchange: ExchangeWrapper, gui_queue: queue.Queue, app_state: AppState = None) -> None:
        self.exchange   = exchange
        self.gui_queue  = gui_queue
        self.app_state  = app_state
        self.frame      = ttk.Frame(parent)

        # Sync pair with app_state or use default
        self._pair      = app_state.current_pair if app_state else "BTC/USDT"
        self._timeframe = app_state.current_timeframe if app_state else "5m"
        
        # Register for pair change notifications
        if app_state:
            app_state.on_pair_change(self._on_pair_changed_external)
        
        self._ohlcv: pd.DataFrame = pd.DataFrame()
        self._ticker: dict        = {}
        self._signals: dict       = {}

        # Guards to prevent pile-up of concurrent fetches
        self._ticker_busy = False
        self._full_busy   = False

        # Live price line handles (set during full chart draw)
        self._price_line = None
        self._price_text = None
        self._price_ylim = None

        # WebSocket for real-time price streaming
        self._ws: GateIOWebSocket = None
        self._ws_active = False

        self._build()
        # REST fallback ticker every 5s + full OHLCV every 30s
        self.frame.after(1_000, self._auto_ticker)
        self.frame.after(2_000, self._auto_full)
        # Check for WS start every 3s (after user connects)
        self.frame.after(3_000, self._ensure_websocket)
    
    def _on_pair_changed_external(self, pair: str):
        """Called when pair changes from another tab."""
        if self._pair != pair:
            self._pair = pair
            # Update UI
            if hasattr(self, '_pair_var'):
                self._pair_var.set(pair)
            # Refresh data
            self._do_full()

    # ------------------------------------------------------------------ #
    # BUILD UI
    # ------------------------------------------------------------------ #

    def _build(self) -> None:
        # ── Top control bar ───────────────────────────────────────────
        ctrl = tk.Frame(self.frame, bg=BG)
        ctrl.pack(fill="x", padx=8, pady=6)

        tk.Label(ctrl, text="PAIR:", fg=GREEN_MID, bg=BG, font=FONT_SMALL).pack(side="left", padx=(0, 4))
        self._pair_var = tk.StringVar(value=self._pair)
        pair_cb = ttk.Combobox(
            ctrl, textvariable=self._pair_var,
            values=DEFAULT_PAIRS, state="readonly", width=16
        )
        pair_cb.pack(side="left", padx=(0, 14))
        pair_cb.bind("<<ComboboxSelected>>", self._on_pair_change)

        tk.Label(ctrl, text="TF:", fg=GREEN_MID, bg=BG, font=FONT_SMALL).pack(side="left", padx=(0, 4))
        self._tf_var = tk.StringVar(value=self._timeframe)
        tf_cb = ttk.Combobox(
            ctrl, textvariable=self._tf_var,
            values=TIMEFRAMES, state="readonly", width=6
        )
        tf_cb.pack(side="left", padx=(0, 14))
        tf_cb.bind("<<ComboboxSelected>>", self._on_pair_change)

        # Auto-refresh indicator (blinking dot)
        self._dot_lbl = tk.Label(ctrl, text="◉", fg=GREEN_DIM, bg=BG, font=FONT_SMALL)
        self._dot_lbl.pack(side="left", padx=4)
        self._dot_state = False

        # Price display — pulses on every WebSocket tick
        self._price_lbl = tk.Label(
            ctrl, text="--", fg=GREEN_HI, bg=BG,
            font=("Courier", 20, "bold")
        )
        self._price_lbl.pack(side="left", padx=20)
        self._price_flash = False

        self._change_lbl = tk.Label(ctrl, text="", fg=GREEN_MID, bg=BG, font=FONT_BODY)
        self._change_lbl.pack(side="left")

        self._refresh_lbl = tk.Label(ctrl, text="", fg=GREEN_DIM, bg=BG, font=FONT_SMALL)
        self._refresh_lbl.pack(side="right", padx=10)

        # ── Main area: chart left, signals right ──────────────────────
        main = tk.Frame(self.frame, bg=BG)
        main.pack(fill="both", expand=True, padx=8, pady=(0, 8))

        chart_frame = tk.Frame(main, bg=CHART_BG,
                               highlightbackground=GREEN_DIM, highlightthickness=1)
        chart_frame.pack(side="left", fill="both", expand=True)

        if MPL_OK:
            self._build_chart(chart_frame)
        else:
            tk.Label(
                chart_frame,
                text="Install matplotlib for charts:\npip install matplotlib",
                fg=YELLOW_HI, bg=CHART_BG, font=FONT_BODY, justify="center"
            ).pack(expand=True)
            self._canvas_widget = None

        sig_frame = tk.Frame(main, bg=BG, width=240)
        sig_frame.pack(side="right", fill="y", padx=(8, 0))
        sig_frame.pack_propagate(False)
        self._build_signals_panel(sig_frame)

    def _build_chart(self, parent: tk.Frame) -> None:
        from matplotlib.gridspec import GridSpec
        self._fig = Figure(figsize=(9, 6), dpi=96, facecolor=CHART_BG)
        # 3 rows: price (55%), volume (20%), RSI (25%)
        gs = GridSpec(5, 1, figure=self._fig, hspace=0.06)
        self._ax     = self._fig.add_subplot(gs[:3, 0], facecolor=CHART_BG)
        self._ax_vol = self._fig.add_subplot(gs[3, 0],  facecolor=CHART_BG, sharex=self._ax)
        self._ax_rsi = self._fig.add_subplot(gs[4, 0],  facecolor=CHART_BG, sharex=self._ax)
        self._fig.subplots_adjust(left=0.03, right=0.92, top=0.94, bottom=0.08)
        for ax in (self._ax, self._ax_vol, self._ax_rsi):
            self._style_axes(ax)
        self._ax.tick_params(labelbottom=False)
        self._ax_vol.tick_params(labelbottom=False)
        self._ax_rsi.set_ylabel("RSI", color=GREEN_DIM, fontsize=6)

        # Mouse interaction: scroll = zoom X, drag = pan
        self._drag_start = None
        self._zoom_xlim  = None
        cw = FigureCanvasTkAgg(self._fig, master=parent)
        cw.get_tk_widget().pack(fill="both", expand=True)
        cw.mpl_connect("scroll_event",        self._on_scroll)
        cw.mpl_connect("button_press_event",  self._on_mouse_press)
        cw.mpl_connect("button_release_event",self._on_mouse_release)
        cw.mpl_connect("motion_notify_event", self._on_mouse_move)
        self._canvas_widget = cw
        self._crosshair_v = None
        self._crosshair_h = None
        cw.draw()

    def _style_axes(self, ax) -> None:
        ax.set_facecolor(CHART_BG)
        ax.tick_params(colors=GREEN_MID, labelsize=7, which="both")
        for spine in ax.spines.values():
            spine.set_color(GREEN_DIM)
        ax.grid(True, color=CHART_GRID, linestyle="--", linewidth=0.5, alpha=0.7)
        ax.yaxis.tick_right()
        ax.yaxis.set_label_position("right")

    def _build_signals_panel(self, parent: tk.Frame) -> None:
        tk.Label(
            parent, text="━━ STRATEGIES ━━",
            fg=GREEN_MID, bg=BG, font=("Courier", 9, "bold")
        ).pack(pady=(6, 4))

        cols = ("name", "signal")
        self._sig_tv = ttk.Treeview(
            parent, columns=cols, show="", height=12, selectmode="none"
        )
        self._sig_tv.column("name",   width=130, anchor="w")
        self._sig_tv.column("signal", width=60,  anchor="center")
        self._sig_tv.pack(fill="x", padx=4)

        self._sig_tv.tag_configure("buy",  foreground=GREEN_HI,  background=BG_PANEL)
        self._sig_tv.tag_configure("sell", foreground=RED_HI,    background=BG_PANEL)
        self._sig_tv.tag_configure("wait", foreground=GREEN_DIM, background=BG_PANEL)

        tk.Frame(parent, bg=GREEN_DIM, height=1).pack(fill="x", pady=6, padx=4)

        self._consensus_lbl = tk.Label(
            parent, text="CONSENSUS: --",
            fg=GREEN_MID, bg=BG, font=("Courier", 9, "bold")
        )
        self._consensus_lbl.pack()

        stats_frame = tk.Frame(parent, bg=BG)
        stats_frame.pack(fill="x", padx=4, pady=8)

        self._stat_labels: dict = {}
        for key, label in [
            ("high", "24h High:"),
            ("low",  "24h Low:"),
            ("vol",  "Volume:"),
            ("bid",  "Bid:"),
            ("ask",  "Ask:"),
        ]:
            row = tk.Frame(stats_frame, bg=BG)
            row.pack(fill="x", pady=1)
            tk.Label(row, text=label, fg=GREEN_DIM, bg=BG, font=FONT_SMALL, width=10, anchor="w").pack(side="left")
            val_lbl = tk.Label(row, text="--", fg=WHITE_DIM, bg=BG, font=FONT_SMALL, anchor="e")
            val_lbl.pack(side="right")
            self._stat_labels[key] = val_lbl

    # ------------------------------------------------------------------ #
    # WEBSOCKET — real-time price stream
    # ------------------------------------------------------------------ #

    def _ensure_websocket(self) -> None:
        """Start WebSocket when exchange connects; restart on pair change."""
        if self.exchange.is_connected and not self._ws_active:
            # Only start if no WS running, or previous one hit max reconnects
            ws_dead = (self._ws is None or
                       (hasattr(self._ws, '_reconnect_count') and
                        self._ws._reconnect_count >= self._ws._MAX_RECONNECTS))
            if ws_dead:
                self._start_websocket()
        # Re-check every 10 seconds (not 3 — avoid restart storm)
        self.frame.after(10_000, self._ensure_websocket)

    def _start_websocket(self) -> None:
        """Connect WebSocket and subscribe to current pair."""
        try:
            if self._ws:
                self._ws.disconnect()
            self._ws = GateIOWebSocket(testnet=self.exchange.is_testnet)
            self._ws.subscribe([self._pair], self._on_ws_tick)
            self._ws_active = True
            logger.info(f"WebSocket subscribed: {self._pair}")
        except Exception as e:
            logger.error(f"WebSocket start error: {e}")
            self._ws_active = False

    def _on_ws_tick(self, data: dict) -> None:
        """WebSocket callback — fires on every price update (sub-second)."""
        try:
            ticker = {
                "last":        data.get("last", 0),
                "percentage":  data.get("change_pct", 0),
                "high":        data.get("high", 0),
                "low":         data.get("low", 0),
                "baseVolume":  data.get("volume", 0),
                "bid":         data.get("last", 0),
                "ask":         data.get("last", 0),
            }
            self.gui_queue.put_nowait({
                "type": "ticker_update",
                "data": {"ticker": ticker, "pair": data.get("symbol", self._pair)}
            })
            self._blink_dot()
            self._pulse_price()
        except Exception:
            pass

    def _pulse_price(self) -> None:
        """Flash price label white briefly on every WS tick."""
        self._price_lbl.config(fg="#ffffff")
        self.frame.after(120, lambda: self._price_lbl.config(fg=GREEN_HI))

    def _update_price_line(self, price: float) -> None:
        """Live price line update — no full chart redraw, just move the line."""
        if not MPL_OK or self._canvas_widget is None:
            return
        try:
            if self._price_line is None or self._price_text is None:
                return
            xmin, xmax = self._ax.get_xlim()
            self._price_line.set_xdata([xmin, xmax])
            self._price_line.set_ydata([price, price])
            self._price_text.set_text(f" ${price:,.2f} ")
            self._price_text.xy = (xmax, price)
            # Expand y-axis if price moves outside current range
            if hasattr(self, "_price_ylim"):
                ymin, ymax = self._price_ylim
                if price < ymin or price > ymax:
                    pad = (ymax - ymin) * 0.04
                    new_ymin = min(ymin, price - pad)
                    new_ymax = max(ymax, price + pad)
                    self._ax.set_ylim(new_ymin, new_ymax)
                    self._price_ylim = (new_ymin, new_ymax)
            self._canvas_widget.draw_idle()
        except Exception:
            pass

    def _stop_websocket(self) -> None:
        if self._ws:
            try:
                self._ws.disconnect()
            except Exception:
                pass
        self._ws = None
        self._ws_active = False

    # ------------------------------------------------------------------ #
    # AUTO-REFRESH LOOPS  (scheduled on main thread via after())
    # ------------------------------------------------------------------ #

    def _auto_ticker(self) -> None:
        """Called every TICKER_INTERVAL_MS — fetches price only."""
        if self.exchange.is_connected and not self._ticker_busy:
            self._ticker_busy = True
            self._blink_dot()
            threading.Thread(target=self._fetch_ticker, daemon=True).start()
        self.frame.after(TICKER_INTERVAL_MS, self._auto_ticker)

    def _auto_full(self) -> None:
        """Called every FULL_INTERVAL_MS — fetches OHLCV + strategies."""
        if self.exchange.is_connected and not self._full_busy:
            self._full_busy = True
            threading.Thread(target=self._fetch_full, daemon=True).start()
        self.frame.after(FULL_INTERVAL_MS, self._auto_full)

    def _blink_dot(self) -> None:
        self._dot_state = not self._dot_state
        self._dot_lbl.config(fg=GREEN_HI if self._dot_state else GREEN_DIM)

    # ------------------------------------------------------------------ #
    # FETCH WORKERS  (run in background threads)
    # ------------------------------------------------------------------ #

    def _fetch_ticker(self) -> None:
        """Fast fetch: ticker only (price, bid, ask, change)."""
        try:
            ticker = self.exchange.fetch_ticker(self._pair)
            self.gui_queue.put_nowait({
                "type": "ticker_update",
                "data": {"ticker": ticker, "pair": self._pair}
            })
        except Exception as e:
            logger.debug(f"Ticker fetch: {e}")
        finally:
            self._ticker_busy = False

    def _fetch_full(self) -> None:
        """Full fetch: OHLCV + ticker + all strategy signals."""
        try:
            ohlcv  = self.exchange.fetch_ohlcv(self._pair, self._timeframe, limit=80)
            ticker = self.exchange.fetch_ticker(self._pair)

            signals = {}         # {name: action_str}  — for display
            signal_details = {}  # {name: full_result}  — for bot tab suggestions
            if ohlcv is not None and not ohlcv.empty and len(ohlcv) >= 30:
                for name in strategy_names():
                    try:
                        params_list = STRATEGY_PARAMS.get(name, [])
                        params = {p["name"]: p["default"] for p in params_list
                                  if isinstance(p, dict) and "name" in p and "default" in p}
                        result = get_strategy(name, params).signal(ohlcv)
                        signals[name] = result.get("action")
                        signal_details[name] = result
                    except Exception:
                        signals[name] = None
                        signal_details[name] = {"action": None, "atr_stop": None, "confidence": 0.0}

            self.gui_queue.put_nowait({
                "type": "market_update",
                "data": {"ohlcv": ohlcv, "ticker": ticker,
                         "signals": signals, "signal_details": signal_details,
                         "pair": self._pair}
            })
        except Exception as e:
            logger.error(f"Full fetch error: {e}")
        finally:
            self._full_busy = False

    # ------------------------------------------------------------------ #
    # PUBLIC API (called from app.py queue dispatcher)
    # ------------------------------------------------------------------ #

    def refresh(self) -> None:
        """Force an immediate full refresh (e.g. on pair/TF change)."""
        if not self.exchange.is_connected:
            return
        self._pair      = self._pair_var.get()
        self._timeframe = self._tf_var.get()
        if not self._full_busy:
            self._full_busy = True
            threading.Thread(target=self._fetch_full, daemon=True).start()

    def on_ticker_update(self, data: dict) -> None:
        """Fast price update — called from main thread."""
        ticker = data.get("ticker", {})
        pair   = data.get("pair", self._pair)
        if pair != self._pair:
            return   # stale tick from previous pair — discard
        self._ticker = ticker or {}
        self._update_price_display(pair)
        self._update_stats()
        # Live price line on chart (no full redraw)
        price = self._ticker.get("last") or 0
        if price:
            self._update_price_line(float(price))
        now = datetime.now().strftime("%H:%M:%S")
        self._refresh_lbl.config(text=f"tick {now}")

    def on_market_update(self, data: dict) -> None:
        """Full update — called from main thread."""
        ohlcv   = data.get("ohlcv")
        ticker  = data.get("ticker", {})
        signals = data.get("signals", {})
        pair    = data.get("pair", self._pair)

        if pair != self._pair:
            return   # stale fetch from previous pair/TF — discard

        if ohlcv is not None and not ohlcv.empty:
            self._ohlcv = ohlcv
        self._ticker  = ticker or {}
        self._signals = signals

        self._update_price_display(pair)
        self._update_chart()
        self._update_signals()
        self._update_stats()
        now = datetime.now().strftime("%H:%M:%S")
        self._refresh_lbl.config(text=f"chart {now}")

    def _on_pair_change(self, _event=None) -> None:
        self._pair      = self._pair_var.get()
        self._timeframe = self._tf_var.get()
        self._ohlcv     = pd.DataFrame()  # clear stale chart
        self._ticker    = {}
        self._signals   = {}
        self._full_busy = False   # unblock so new fetch starts immediately
        # Restart WebSocket for new pair
        self._ws_active = False
        
        # Sync with app_state
        if self.app_state:
            self.app_state.current_pair = self._pair
            self.app_state.current_timeframe = self._timeframe
        
        self.refresh()

    # ------------------------------------------------------------------ #
    # DISPLAY UPDATES  (main thread only)
    # ------------------------------------------------------------------ #

    def _update_price_display(self, pair: str) -> None:
        price  = self._ticker.get("last", 0) or 0
        change = self._ticker.get("percentage", 0) or 0
        if price:
            self._price_lbl.config(text=f"{pair}   ${price:,.4f}")
        if change is not None:
            arrow = "▲" if change >= 0 else "▼"
            self._change_lbl.config(
                text=f"{arrow} {change:+.2f}%",
                fg=GREEN_HI if change >= 0 else RED_HI
            )

    # ── Mouse interaction ─────────────────────────────────────────────────

    def _on_scroll(self, event) -> None:
        """Scroll wheel = zoom X axis in/out."""
        if event.xdata is None:
            return
        ax = self._ax
        xmin, xmax = ax.get_xlim()
        span = xmax - xmin
        factor = 0.85 if event.button == "up" else 1.15
        new_span = span * factor
        cx = event.xdata
        ax.set_xlim(cx - new_span * (cx - xmin) / span,
                    cx + new_span * (xmax - cx) / span)
        self._canvas_widget.draw_idle()

    def _on_mouse_press(self, event) -> None:
        if event.button == 1 and event.xdata is not None:
            self._drag_start = (event.xdata, self._ax.get_xlim())

    def _on_mouse_release(self, event) -> None:
        self._drag_start = None

    def _on_mouse_move(self, event) -> None:
        if event.xdata is None or event.inaxes not in (self._ax, self._ax_vol, self._ax_rsi):
            return
        # Drag pan
        if self._drag_start and event.button == 1:
            x0, (xmin0, xmax0) = self._drag_start
            dx = x0 - event.xdata
            self._ax.set_xlim(xmin0 + dx, xmax0 + dx)
            self._canvas_widget.draw_idle()
            return
        # Crosshair
        self._draw_crosshair(event.xdata, event.ydata)

    def _draw_crosshair(self, x, y) -> None:
        ax = self._ax
        if self._crosshair_v:
            try:
                self._crosshair_v.remove()
                self._crosshair_h.remove()
            except Exception:
                pass
        self._crosshair_v = ax.axvline(x, color=GREEN_DIM, linewidth=0.6,
                                       linestyle=":", alpha=0.8, zorder=20)
        self._crosshair_h = ax.axhline(y, color=GREEN_DIM, linewidth=0.6,
                                       linestyle=":", alpha=0.8, zorder=20)
        # Show price in header
        xi = int(round(x))
        if hasattr(self, "_chart_df") and 0 <= xi < len(self._chart_df):
            row = self._chart_df.iloc[xi]
            self._refresh_lbl.config(
                text=f"O:{row.open:,.2f}  H:{row.high:,.2f}  L:{row.low:,.2f}  C:{row.close:,.2f}"
            )
        self._canvas_widget.draw_idle()

    # ─────────────────────────────────────────────────────────────────────

    def _update_chart(self) -> None:
        if not MPL_OK or self._canvas_widget is None:
            return
        if self._ohlcv is None or self._ohlcv.empty:
            return
        try:
            import numpy as np
            from gatebot import indicators as ind

            df = self._ohlcv.tail(80).reset_index(drop=False)
            self._chart_df = df   # store for crosshair OHLCV display
            n  = len(df)
            xs = list(range(n))

            ax      = self._ax
            ax_vol  = getattr(self, "_ax_vol", None)
            ax_rsi  = getattr(self, "_ax_rsi", None)

            # Invalidate live price line handles (full redraw in progress)
            self._price_line = None
            self._price_text = None

            # Save xlim for zoom persistence
            saved_xlim = ax.get_xlim() if ax.get_xlim() != (0.0, 1.0) else None

            ax.clear()
            self._style_axes(ax)
            ax.tick_params(labelbottom=False)
            if ax_vol:
                ax_vol.clear()
                self._style_axes(ax_vol)
                ax_vol.tick_params(labelbottom=False)
            if ax_rsi:
                ax_rsi.clear()
                self._style_axes(ax_rsi)

            # ── Bollinger Bands background fill ──────────────────────────
            if n >= 20:
                try:
                    bb_up, bb_mid, bb_lo = ind.bollinger_bands(df["close"], 20, 2.0)
                    ax.fill_between(xs, bb_lo.values, bb_up.values,
                                    alpha=0.06, color=GREEN_MID, zorder=1)
                    ax.plot(xs, bb_up.values, color=GREEN_DIM, linewidth=0.5,
                            alpha=0.5, linestyle="--", zorder=2)
                    ax.plot(xs, bb_lo.values, color=GREEN_DIM, linewidth=0.5,
                            alpha=0.5, linestyle="--", zorder=2)
                    ax.plot(xs, bb_mid.values, color="#004400", linewidth=0.6,
                            alpha=0.6, zorder=2)
                except Exception:
                    pass

            # ── Candles with phosphor glow ──────────────────────────────
            bull_xs, bull_lo, bull_hi, bull_bot, bull_h = [], [], [], [], []
            bear_xs, bear_lo, bear_hi, bear_bot, bear_h = [], [], [], [], []

            for i, row in enumerate(df.itertuples()):
                op = row.open; hi = row.high; lo = row.low; cl = row.close
                body_h = max(abs(cl - op), hi * 0.0003)
                if cl >= op:
                    bull_xs.append(i);  bull_lo.append(lo);  bull_hi.append(hi)
                    bull_bot.append(op); bull_h.append(body_h)
                else:
                    bear_xs.append(i);  bear_lo.append(lo);  bear_hi.append(hi)
                    bear_bot.append(cl); bear_h.append(body_h)

            # Draw wicks
            for xi, lo, hi in zip(bull_xs, bull_lo, bull_hi):
                ax.plot([xi, xi], [lo, hi], color=CANDLE_BULL, lw=0.9, alpha=0.9, zorder=4)
            for xi, lo, hi in zip(bear_xs, bear_lo, bear_hi):
                ax.plot([xi, xi], [lo, hi], color=CANDLE_BEAR, lw=0.9, alpha=0.9, zorder=4)

            # Glow pass
            ax.bar(bull_xs, bull_h, bottom=bull_bot, color=CANDLE_BULL,
                   width=0.9, alpha=0.15, zorder=3)
            ax.bar(bear_xs, bear_h, bottom=bear_bot, color=CANDLE_BEAR,
                   width=0.9, alpha=0.15, zorder=3)
            # Crisp bodies
            ax.bar(bull_xs, bull_h, bottom=bull_bot, color=CANDLE_BULL,
                   width=0.65, alpha=0.92, zorder=5)
            ax.bar(bear_xs, bear_h, bottom=bear_bot, color=CANDLE_BEAR,
                   width=0.65, alpha=0.92, zorder=5)

            # ── EMA 9 + EMA 21 overlays ──────────────────────────────────
            for period, color, lw in [(9, "#00ffff", 1.1), (21, YELLOW_HI, 1.2)]:
                if n >= period:
                    try:
                        ema = ind.ema(df["close"], period)
                        ax.plot(xs, ema.values, color=color, linewidth=lw,
                                alpha=0.8, zorder=6)
                        ax.annotate(
                            f"EMA{period} {ema.iloc[-1]:,.1f}",
                            xy=(n - 1, ema.iloc[-1]),
                            xytext=(3, 0), textcoords="offset points",
                            color=color, fontsize=6, alpha=0.85
                        )
                    except Exception:
                        pass

            # ── Fix y-axis to actual price range ─────────────────────────
            price_lo = df["low"].min()
            price_hi = df["high"].max()
            price_pad = (price_hi - price_lo) * 0.04
            ymin = price_lo - price_pad
            ymax = price_hi + price_pad
            ax.set_ylim(ymin, ymax)
            self._price_ylim = (ymin, ymax)

            # ── CRT scanlines ────────────────────────────────────────────
            yr = ymax - ymin if ymax != ymin else 1
            step = yr / 60
            import numpy as _np
            for y in _np.arange(ymin, ymax, step * 2):
                ax.axhspan(y, min(y + step, ymax), alpha=0.015,
                           color=CHART_LINE, linewidth=0)

            # ── Current price line (stored for live WS updates) ──────────
            cur_price = self._ticker.get("last") or (df["close"].iloc[-1] if n else None)
            self._price_line = None
            self._price_text = None
            if cur_price:
                (self._price_line,) = ax.plot(
                    [ax.get_xlim()[0], ax.get_xlim()[1]],
                    [cur_price, cur_price],
                    color=GREEN_HI, linewidth=1.0,
                    linestyle="--", alpha=0.8, zorder=10
                )
                self._price_text = ax.annotate(
                    f" ${cur_price:,.2f} ",
                    xy=(n, cur_price), xytext=(3, 0),
                    textcoords="offset points",
                    color="#000000", fontsize=7, fontweight="bold",
                    bbox=dict(boxstyle="square,pad=0.2",
                              fc=GREEN_HI, ec=GREEN_HI, alpha=0.95),
                    zorder=11
                )

            # ── Volume bars ───────────────────────────────────────────────
            if ax_vol and "volume" in df.columns:
                vol_bull = [(i, r.volume) for i, r in enumerate(df.itertuples()) if r.close >= r.open]
                vol_bear = [(i, r.volume) for i, r in enumerate(df.itertuples()) if r.close < r.open]
                if vol_bull:
                    vx, vy = zip(*vol_bull)
                    ax_vol.bar(vx, vy, color=CANDLE_BULL, width=0.65, alpha=0.7, linewidth=0)
                if vol_bear:
                    vx, vy = zip(*vol_bear)
                    ax_vol.bar(vx, vy, color=CANDLE_BEAR, width=0.65, alpha=0.7, linewidth=0)
                ax_vol.yaxis.tick_right()
                ax_vol.tick_params(axis="y", labelsize=5, colors=GREEN_DIM)
                ax_vol.set_ylabel("VOL", color=GREEN_DIM, fontsize=5)

            # ── RSI panel ─────────────────────────────────────────────────
            if ax_rsi and n >= 14:
                try:
                    rsi = ind.rsi(df["close"], 14)
                    ax_rsi.plot(xs, rsi.values, color="#00ffff",
                                linewidth=1.0, alpha=0.85, zorder=5)
                    # Overbought/oversold zones
                    ax_rsi.fill_between(xs, 70, rsi.values,
                                        where=rsi.values >= 70, alpha=0.18,
                                        color=RED_HI, zorder=3)
                    ax_rsi.fill_between(xs, rsi.values, 30,
                                        where=rsi.values <= 30, alpha=0.18,
                                        color=CANDLE_BULL, zorder=3)
                    ax_rsi.axhline(70, color=RED_HI,     linewidth=0.5, linestyle="--", alpha=0.5)
                    ax_rsi.axhline(30, color=CANDLE_BULL, linewidth=0.5, linestyle="--", alpha=0.5)
                    ax_rsi.axhline(50, color=GREEN_DIM,   linewidth=0.4, linestyle=":",  alpha=0.4)
                    ax_rsi.set_ylim(0, 100)
                    ax_rsi.set_yticks([30, 50, 70])
                    ax_rsi.tick_params(axis="y", labelsize=5, colors=GREEN_DIM)
                    ax_rsi.yaxis.tick_right()
                    # Current RSI value label
                    cur_rsi = rsi.iloc[-1]
                    rsi_color = RED_HI if cur_rsi >= 70 else (CANDLE_BULL if cur_rsi <= 30 else "#00ffff")
                    ax_rsi.annotate(
                        f"RSI {cur_rsi:.0f}",
                        xy=(n - 1, cur_rsi), xytext=(3, 0),
                        textcoords="offset points",
                        color=rsi_color, fontsize=6, fontweight="bold"
                    )
                except Exception:
                    pass

            # ── X-axis timestamps (on RSI or vol panel) ───────────────────
            ts_ax = ax_rsi or ax_vol
            if ts_ax:
                ts_col = None
                for c in ("timestamp", "date", "datetime"):
                    if c in df.columns:
                        ts_col = c; break
                if ts_col:
                    tick_step = max(1, n // 8)
                    tpos, tlbl = [], []
                    for pos in range(0, n, tick_step):
                        tpos.append(pos)
                        try:
                            ts = pd.to_datetime(df[ts_col].iloc[pos], unit="ms")
                            tlbl.append(ts.strftime("%H:%M"))
                        except Exception:
                            tlbl.append("")
                    ts_ax.set_xticks(tpos)
                    ts_ax.set_xticklabels(tlbl, fontsize=6, color=GREEN_MID)

            # ── Restore/set x limits ─────────────────────────────────────
            if saved_xlim and saved_xlim != (0.0, 1.0):
                ax.set_xlim(saved_xlim)
            else:
                ax.set_xlim(-1, n + 1)

            ax.set_title(
                f"{self._pair}  {self._timeframe}  |  "
                f"BB · EMA9 · EMA21 · RSI",
                color=GREEN_MID, fontsize=8, fontfamily="monospace", pad=4
            )
            self._canvas_widget.draw_idle()
        except Exception as e:
            logger.error(f"Chart draw error: {e}")

    def _update_signals(self) -> None:
        for row in self._sig_tv.get_children():
            self._sig_tv.delete(row)

        buy_count = sell_count = 0
        total_strats = len(strategy_names())
        for name in strategy_names():
            action = self._signals.get(name)
            if action == "buy":
                sig_text, tag = "▲ BUY",  "buy";  buy_count  += 1
            elif action == "sell":
                sig_text, tag = "▼ SELL", "sell"; sell_count += 1
            else:
                sig_text, tag = "— WAIT", "wait"
            self._sig_tv.insert("", "end", values=(name, sig_text), tags=(tag,))

        if buy_count > sell_count:
            consensus = f"▲ BUY  {buy_count}/{total_strats}"
            color = GREEN_HI
        elif sell_count > buy_count:
            consensus = f"▼ SELL  {sell_count}/{total_strats}"
            color = RED_HI
        else:
            consensus = "NEUTRAL"
            color = YELLOW_HI if (buy_count + sell_count) else GREEN_DIM

        self._consensus_lbl.config(text=f"CONSENSUS: {consensus}", fg=color)

    def _update_stats(self) -> None:
        t = self._ticker
        for key, getter in [
            ("high", lambda: f"${t['high']:,.4f}"     if t.get("high")       else "--"),
            ("low",  lambda: f"${t['low']:,.4f}"      if t.get("low")        else "--"),
            ("vol",  lambda: f"{t['baseVolume']:,.0f}" if t.get("baseVolume") else "--"),
            ("bid",  lambda: f"${t['bid']:,.4f}"      if t.get("bid")        else "--"),
            ("ask",  lambda: f"${t['ask']:,.4f}"      if t.get("ask")        else "--"),
        ]:
            try:
                self._stat_labels[key].config(text=getter())
            except Exception:
                self._stat_labels[key].config(text="--")
