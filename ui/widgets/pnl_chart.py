"""
gatebot/ui/widgets/pnl_chart.py
Live P&L dashboard widget — equity curve + drawdown chart.
Also shows running summary stats cards alongside the chart.
"""

import tkinter as tk
from tkinter import ttk
import pandas as pd
import matplotlib.pyplot as plt
from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg
import matplotlib.gridspec as gridspec

from gatebot.config import (
    CHART_BG, BG_MID, BG_PANEL, BG_DARK,
    FG_DIM, FG_MAIN, FG_BRIGHT,
    ACCENT, GREEN, RED, YELLOW, TEAL,
    FONT_MONO, FONT_BOLD, FONT_TITLE,
)
from gatebot import indicators as ind


class PnLChart(ttk.Frame):
    """
    Embedded equity-curve + drawdown chart with stat cards.
    Layout:
      Left  (stats cards):  Total PnL | Win Rate | Sharpe | Max DD
      Right (chart):        Equity Curve (top) + Drawdown (bottom)
    """

    def __init__(self, parent, **kwargs):
        super().__init__(parent, **kwargs)
        self.configure(style="TFrame")
        self._equity:  list = [1.0]
        self._labels:  dict = {}
        self._build()

    # ── Construction ──────────────────────────────────────────────────────────

    def _build(self) -> None:
        self.columnconfigure(0, weight=0)
        self.columnconfigure(1, weight=1)
        self.rowconfigure(0, weight=1)

        self._build_stats_panel()
        self._build_chart_panel()

    def _build_stats_panel(self) -> None:
        panel = ttk.Frame(self, style="Card.TFrame")
        panel.grid(row=0, column=0, sticky=tk.NSEW, padx=(8, 4), pady=8)
        panel.configure(width=180)

        ttk.Label(panel, text="P&L SUMMARY", style="Header.TLabel").pack(
            fill=tk.X, padx=10, pady=(12, 8))

        stats = [
            ("Total PnL",    "—",    FG_BRIGHT),
            ("Win Rate",     "—%",   FG_MAIN),
            ("Profit Factor","—",    FG_MAIN),
            ("Sharpe Ratio", "—",    FG_MAIN),
            ("Max Drawdown", "—%",   RED),
            ("Total Trades", "—",    FG_MAIN),
            ("Best Trade",   "—%",   GREEN),
            ("Worst Trade",  "—%",   RED),
        ]

        for label, default, color in stats:
            card = tk.Frame(panel, bg=BG_PANEL, padx=10, pady=8)
            card.pack(fill=tk.X, padx=8, pady=3)
            tk.Label(card, text=label, bg=BG_PANEL, fg=FG_DIM,
                     font=("Consolas", 8)).pack(anchor="w")
            val_lbl = tk.Label(card, text=default, bg=BG_PANEL, fg=color,
                                font=("Consolas", 13, "bold"))
            val_lbl.pack(anchor="w")
            self._labels[label] = val_lbl

    def _build_chart_panel(self) -> None:
        chart_frame = ttk.Frame(self, style="Card.TFrame")
        chart_frame.grid(row=0, column=1, sticky=tk.NSEW, padx=(4, 8), pady=8)

        self._fig = plt.figure(figsize=(9, 5))
        gs = gridspec.GridSpec(2, 1, height_ratios=[3, 1], hspace=0.06,
                               figure=self._fig)
        self._ax_eq = self._fig.add_subplot(gs[0])
        self._ax_dd = self._fig.add_subplot(gs[1], sharex=self._ax_eq)

        for ax in (self._ax_eq, self._ax_dd):
            ax.set_facecolor(BG_MID)
            ax.tick_params(colors=FG_DIM, labelsize=8)
            ax.grid(True, alpha=0.2, color=BG_PANEL)

        self._ax_eq.set_ylabel("Equity (norm.)", color=FG_DIM, fontsize=8)
        self._ax_dd.set_ylabel("Drawdown",      color=FG_DIM, fontsize=8)

        # Placeholder text
        self._ax_eq.text(0.5, 0.5, "No trades yet — start bot or run backtest",
                          transform=self._ax_eq.transAxes,
                          ha="center", va="center", color=FG_DIM, fontsize=10)

        self._canvas = FigureCanvasTkAgg(self._fig, master=chart_frame)
        self._canvas.get_tk_widget().pack(fill=tk.BOTH, expand=True)
        self._canvas.draw_idle()

    # ── Public API ────────────────────────────────────────────────────────────

    def update_from_trades(self, trades: list) -> None:
        """
        Accepts a list of trade dicts with 'pnl_pct' key.
        Recomputes all stats and redraws.  Call from main thread only.
        """
        if not trades:
            return

        pnl_series = pd.Series([t.get("pnl_pct", 0.0) for t in trades])
        equity_curve = [1.0]
        for r in pnl_series:
            equity_curve.append(equity_curve[-1] * (1 + r / 100.0))

        eq = pd.Series(equity_curve)
        self._update_stats(pnl_series, eq)
        self._redraw_chart(eq)

    def update_from_equity(self, equity: list) -> None:
        """Accept pre-computed equity list (e.g., from backtest result)."""
        eq = pd.Series(equity)
        pnl_series = eq.pct_change().dropna() * 100
        self._update_stats(pnl_series, eq)
        self._redraw_chart(eq)

    # ── Internal ──────────────────────────────────────────────────────────────

    def _update_stats(self, pnl: pd.Series, equity: pd.Series) -> None:
        total_pnl = float(pnl.sum())
        wr        = ind.win_rate(pnl) * 100
        pf        = ind.profit_factor(pnl)
        sh        = ind.sharpe_ratio(pnl / 100)
        mdd       = ind.max_drawdown(equity) * 100
        best      = float(pnl.max()) if len(pnl) > 0 else 0
        worst     = float(pnl.min()) if len(pnl) > 0 else 0

        pnl_col = GREEN if total_pnl >= 0 else RED
        self._labels["Total PnL"].config(
            text=f"{total_pnl:+.2f}%", fg=pnl_col)
        self._labels["Win Rate"].config(
            text=f"{wr:.1f}%")
        self._labels["Profit Factor"].config(
            text=f"{pf:.2f}" if pf != float("inf") else "∞")
        self._labels["Sharpe Ratio"].config(
            text=f"{sh:.3f}")
        self._labels["Max Drawdown"].config(
            text=f"{mdd:.2f}%")
        self._labels["Total Trades"].config(
            text=str(len(pnl)))
        self._labels["Best Trade"].config(
            text=f"{best:+.2f}%")
        self._labels["Worst Trade"].config(
            text=f"{worst:+.2f}%")

    def _redraw_chart(self, equity: pd.Series) -> None:
        n = len(equity)
        x = range(n)

        # Equity curve
        ax = self._ax_eq
        ax.cla()
        ax.set_facecolor(BG_MID)
        ax.grid(True, alpha=0.2, color=BG_PANEL)
        ax.plot(x, equity.values, color=ACCENT, linewidth=1.5, zorder=3)
        ax.fill_between(x, equity.values, 1.0,
                         where=(equity.values >= 1.0),
                         color=GREEN, alpha=0.12, zorder=2)
        ax.fill_between(x, equity.values, 1.0,
                         where=(equity.values < 1.0),
                         color=RED, alpha=0.12, zorder=2)
        ax.axhline(1.0, color=FG_DIM, linewidth=0.8, linestyle="--")
        ax.set_ylabel("Equity", color=FG_DIM, fontsize=8)
        ax.set_title("Equity Curve", color=FG_DIM, fontsize=9, loc="left")

        # Drawdown
        ax2 = self._ax_dd
        ax2.cla()
        ax2.set_facecolor(BG_MID)
        ax2.grid(True, alpha=0.2, color=BG_PANEL)
        peak = equity.cummax()
        dd   = (equity - peak) / peak.replace(0, 1e-10) * 100
        ax2.fill_between(x, dd.values, 0, color=RED, alpha=0.4, zorder=2)
        ax2.plot(x, dd.values, color=RED, linewidth=0.8, zorder=3)
        ax2.axhline(0, color=FG_DIM, linewidth=0.5)
        ax2.set_ylabel("DD %", color=FG_DIM, fontsize=8)

        plt.setp(ax.get_xticklabels(), visible=False)
        self._canvas.draw_idle()
