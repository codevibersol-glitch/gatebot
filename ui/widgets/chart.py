"""
gatebot/ui/widgets/chart.py
CandlestickChart — embeds matplotlib in a Tkinter frame.
Subplots: Candlesticks + EMA20/50 + BB | Volume | RSI
"""

import tkinter as tk
from tkinter import ttk
import pandas as pd
import matplotlib
matplotlib.use("TkAgg")
import matplotlib.pyplot as plt
import matplotlib.gridspec as gridspec
from matplotlib.patches import Rectangle
from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg
from matplotlib.ticker import FuncFormatter

from gatebot.config import (
    CHART_BG, CHART_GRID, CANDLE_BULL, CANDLE_BEAR,
    ACCENT, ACCENT2, FG_MAIN, FG_DIM, YELLOW, BG_MID,
    GREEN, RED,
)
from gatebot import indicators as ind


class CandlestickChart(ttk.Frame):
    """
    Self-contained chart widget with three subplots:
    - [0] Candlesticks + EMA20 + EMA50 + Bollinger Bands
    - [1] Volume bars
    - [2] RSI with overbought/oversold bands
    """

    def __init__(self, parent, **kwargs):
        super().__init__(parent, **kwargs)
        self._build()

    def _build(self) -> None:
        fig = plt.Figure(figsize=(10, 7), facecolor=CHART_BG)
        gs  = gridspec.GridSpec(3, 1, figure=fig,
                                height_ratios=[4, 1.2, 1.2],
                                hspace=0.05)

        self._ax_candle = fig.add_subplot(gs[0])
        self._ax_vol    = fig.add_subplot(gs[1], sharex=self._ax_candle)
        self._ax_rsi    = fig.add_subplot(gs[2], sharex=self._ax_candle)

        for ax in (self._ax_candle, self._ax_vol, self._ax_rsi):
            ax.set_facecolor(CHART_BG)
            ax.tick_params(colors=FG_DIM, labelsize=7)
            ax.spines["top"].set_visible(False)
            ax.spines["right"].set_visible(False)
            for spine in ax.spines.values():
                spine.set_edgecolor(CHART_GRID)

        plt.setp(self._ax_candle.get_xticklabels(), visible=False)
        plt.setp(self._ax_vol.get_xticklabels(),    visible=False)

        self._fig    = fig
        self._canvas = FigureCanvasTkAgg(fig, master=self)
        self._canvas.get_tk_widget().pack(fill=tk.BOTH, expand=True)

    def update(self, df: pd.DataFrame, pair: str = "", tf: str = "") -> None:
        """Redraw chart with new OHLCV data."""
        try:
            if df is None or df.empty or len(df) < 5:
                return

            df = df.tail(120).copy().reset_index(drop=True)
            n  = len(df)
            xs = range(n)

            ax0 = self._ax_candle
            ax1 = self._ax_vol
            ax2 = self._ax_rsi

            ax0.cla(); ax1.cla(); ax2.cla()

            # ── Candlesticks ───────────────────────────────────────────────
            for i, row in df.iterrows():
                o, h, l, c = row["open"], row["high"], row["low"], row["close"]
                color = CANDLE_BULL if c >= o else CANDLE_BEAR
                # Body
                ax0.add_patch(Rectangle(
                    (i - 0.35, min(o, c)), 0.7, abs(c - o),
                    color=color, zorder=3
                ))
                # Wick
                ax0.plot([i, i], [l, h], color=color, linewidth=0.8, zorder=2)

            # ── EMA 20 & 50 ───────────────────────────────────────────────
            ema20 = ind.ema(df["close"], 20)
            ema50 = ind.ema(df["close"], 50)
            ax0.plot(xs, ema20, color=ACCENT,  linewidth=1.0, label="EMA20", zorder=4)
            ax0.plot(xs, ema50, color=ACCENT2, linewidth=1.0, label="EMA50", zorder=4)

            # ── Bollinger Bands ────────────────────────────────────────────
            if n >= 20:
                bb_u, bb_m, bb_l = ind.bollinger_bands(df["close"], 20, 2.0)
                ax0.plot(xs, bb_u, color=YELLOW, linewidth=0.6, linestyle="--", alpha=0.7)
                ax0.plot(xs, bb_l, color=YELLOW, linewidth=0.6, linestyle="--", alpha=0.7)
                
            # ... rest of chart code
        except Exception as e:
            import logging
            logging.getLogger("gatebot.chart").error(f"Chart update error: {e}")
            ax0.fill_between(xs, bb_l, bb_u, alpha=0.04, color=YELLOW)

        # Axis formatting
        ax0.set_xlim(-0.5, n - 0.5)
        ax0.set_facecolor(CHART_BG)
        ax0.yaxis.tick_right()
        ax0.tick_params(colors=FG_DIM, labelsize=7)
        ax0.yaxis.label.set_color(FG_DIM)
        for spine in ax0.spines.values():
            spine.set_edgecolor(CHART_GRID)
        ax0.grid(True, color=CHART_GRID, linewidth=0.4, alpha=0.5)
        ax0.legend(loc="upper left", fontsize=7, facecolor=CHART_BG,
                   edgecolor=CHART_GRID, labelcolor=FG_DIM)
        title = f"{pair}  {tf}" if pair else ""
        ax0.set_title(title, color=FG_MAIN, fontsize=9, pad=4)

        # ── Volume bars ───────────────────────────────────────────────
        colors = [CANDLE_BULL if df["close"].iloc[i] >= df["open"].iloc[i]
                  else CANDLE_BEAR for i in range(n)]
        ax1.bar(xs, df["volume"], color=colors, width=0.7, alpha=0.7)
        ax1.set_facecolor(CHART_BG)
        ax1.yaxis.tick_right()
        ax1.tick_params(colors=FG_DIM, labelsize=6)
        for spine in ax1.spines.values():
            spine.set_edgecolor(CHART_GRID)
        ax1.grid(True, color=CHART_GRID, linewidth=0.4, alpha=0.4)
        ax1.set_ylabel("Vol", color=FG_DIM, fontsize=7)
        ax1.yaxis.set_label_position("right")

        # ── RSI ───────────────────────────────────────────────────────
        if n >= 14:
            rsi_vals = ind.rsi(df["close"], 14)
            ax2.plot(xs, rsi_vals, color=ACCENT, linewidth=0.9, zorder=3)
            ax2.axhline(70, color=RED,   linewidth=0.6, linestyle="--", alpha=0.6)
            ax2.axhline(30, color=GREEN, linewidth=0.6, linestyle="--", alpha=0.6)
            ax2.fill_between(xs, 70, rsi_vals, where=(rsi_vals > 70),
                             color=RED, alpha=0.12)
            ax2.fill_between(xs, 30, rsi_vals, where=(rsi_vals < 30),
                             color=GREEN, alpha=0.12)
            ax2.set_ylim(0, 100)
        ax2.set_facecolor(CHART_BG)
        ax2.yaxis.tick_right()
        ax2.tick_params(colors=FG_DIM, labelsize=6)
        for spine in ax2.spines.values():
            spine.set_edgecolor(CHART_GRID)
        ax2.grid(True, color=CHART_GRID, linewidth=0.4, alpha=0.4)
        ax2.set_ylabel("RSI", color=FG_DIM, fontsize=7)
        ax2.yaxis.set_label_position("right")

        # X-axis labels on RSI plot
        tick_step = max(1, n // 8)
        ticks = list(range(0, n, tick_step))
        ax2.set_xticks(ticks)
        ax2.set_xticklabels(
            [str(df.index[t])[:16] if t < n else "" for t in ticks],
            rotation=20, ha="right", fontsize=6, color=FG_DIM
        )

        self._canvas.draw_idle()
