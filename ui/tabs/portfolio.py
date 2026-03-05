"""
gatebot/ui/tabs/portfolio.py
Portfolio Analytics tab — full performance metrics + trade history + P&L chart.
"""

import csv
import tkinter as tk
from tkinter import ttk, filedialog

import pandas as pd

from gatebot.config import GREEN, RED, FG_DIM, FG_BRIGHT, ACCENT, TEAL
from gatebot.ui.widgets.pnl_chart import PnLChart
from gatebot import indicators as ind


class PortfolioTab(ttk.Frame):
    """
    Displays aggregated performance metrics, a scrollable trade log table,
    and an embedded equity-curve + drawdown chart.

    Data is populated via update_trades(trades: list[dict]).
    Each trade dict should have at least: pnl_pct, side, symbol,
    entry_price, exit_price, entry_time, exit_time.
    """

    def __init__(self, parent, on_export_csv, **kwargs):
        super().__init__(parent, **kwargs)
        self._on_export_csv = on_export_csv
        self._trades: list = []
        self._build()

    # ── Construction ──────────────────────────────────────────────────────────

    def _build(self) -> None:
        self.rowconfigure(1, weight=1)
        self.columnconfigure(0, weight=1)

        self._build_toolbar()
        self._build_content()

    def _build_toolbar(self) -> None:
        bar = ttk.Frame(self, style="Panel.TFrame")
        bar.grid(row=0, column=0, sticky=tk.EW)

        ttk.Label(bar, text=" PORTFOLIO ANALYTICS",
                  style="Header.TLabel").pack(side=tk.LEFT, padx=12, pady=8)

        ttk.Button(bar, text="Export CSV", style="Ghost.TButton",
                   command=self._do_export).pack(side=tk.RIGHT, padx=12, pady=8)
        ttk.Button(bar, text="↺ Refresh", style="Ghost.TButton",
                   command=self._refresh_display).pack(side=tk.RIGHT, padx=4, pady=8)

    def _build_content(self) -> None:
        content = ttk.Frame(self)
        content.grid(row=1, column=0, sticky=tk.NSEW, padx=6, pady=6)
        content.rowconfigure(0, weight=1)
        content.columnconfigure(0, weight=2)
        content.columnconfigure(1, weight=3)

        self._build_left(content)
        self._build_right(content)

    def _build_left(self, parent: ttk.Frame) -> None:
        left = ttk.Frame(parent)
        left.grid(row=0, column=0, sticky=tk.NSEW, padx=(0, 4))
        left.rowconfigure(1, weight=1)
        left.columnconfigure(0, weight=1)

        # PnL chart (top)
        self.pnl_chart = PnLChart(left)
        self.pnl_chart.grid(row=0, column=0, sticky=tk.NSEW, pady=(0, 6))

        # Metrics grid (bottom)
        metrics_frame = ttk.LabelFrame(left, text=" Metrics by Strategy ")
        metrics_frame.grid(row=1, column=0, sticky=tk.NSEW)

        cols = ["Strategy", "Trades", "Win%", "PnL%", "Sharpe", "Max DD%"]
        self._metrics_tree = ttk.Treeview(
            metrics_frame, columns=cols, show="headings", height=8)
        for c in cols:
            self._metrics_tree.heading(c, text=c)
            self._metrics_tree.column(c, width=80, anchor=tk.E)
        self._metrics_tree.column("Strategy", width=130, anchor=tk.W)
        self._metrics_tree.pack(fill=tk.BOTH, expand=True, padx=4, pady=4)

    def _build_right(self, parent: ttk.Frame) -> None:
        right = ttk.Frame(parent)
        right.grid(row=0, column=1, sticky=tk.NSEW, padx=(4, 0))
        right.rowconfigure(0, weight=1)
        right.columnconfigure(0, weight=1)

        frame = ttk.LabelFrame(right, text=" All Trades ")
        frame.grid(row=0, column=0, sticky=tk.NSEW)
        frame.rowconfigure(0, weight=1)
        frame.columnconfigure(0, weight=1)

        cols = ["Time", "Symbol", "Strategy", "Side",
                "Entry", "Exit", "PnL %", "Dry"]
        self._trades_tree = ttk.Treeview(
            frame, columns=cols, show="headings", height=30)
        for c in cols:
            self._trades_tree.heading(c, text=c)
            self._trades_tree.column(c, width=90, anchor=tk.E)
        self._trades_tree.column("Time",     width=100, anchor=tk.W)
        self._trades_tree.column("Symbol",   width=90,  anchor=tk.W)
        self._trades_tree.column("Strategy", width=120, anchor=tk.W)
        self._trades_tree.tag_configure("win",  foreground=GREEN)
        self._trades_tree.tag_configure("loss", foreground=RED)
        self._trades_tree.grid(row=0, column=0, sticky=tk.NSEW, padx=4, pady=4)

        vsb = ttk.Scrollbar(frame, orient=tk.VERTICAL,
                             command=self._trades_tree.yview)
        self._trades_tree.configure(yscrollcommand=vsb.set)
        vsb.grid(row=0, column=1, sticky=tk.NS)

    # ── Public API ────────────────────────────────────────────────────────────

    def update_trades(self, trades: list) -> None:
        """Accept a list of completed trade dicts and refresh all views."""
        self._trades = list(trades)
        self._refresh_display()

    def append_trade(self, trade: dict) -> None:
        """Add a single new trade and refresh."""
        self._trades.append(trade)
        self._refresh_display()

    # ── Internal ──────────────────────────────────────────────────────────────

    def _refresh_display(self) -> None:
        if not self._trades:
            return
        self._update_trades_table()
        self._update_metrics_table()
        self.pnl_chart.update_from_trades(self._trades)

    def _update_trades_table(self) -> None:
        self._trades_tree.delete(*self._trades_tree.get_children())
        for t in reversed(self._trades):   # newest first
            pnl  = t.get("pnl_pct", t.get("pnl", 0)) or 0
            tag  = "win" if pnl >= 0 else "loss"
            dry_flag = "●" if t.get("dry_run", t.get("dry", True)) else ""
            ts   = str(t.get("exit_time", t.get("entry_time", "")))[:16]
            self._trades_tree.insert("", tk.END, tags=(tag,), values=(
                ts,
                t.get("symbol", ""),
                t.get("strategy", ""),
                (t.get("side", "") or "").upper(),
                _fmt4(t.get("entry_price", t.get("entry", 0))),
                _fmt4(t.get("exit_price",  t.get("exit",  0))),
                f"{pnl:+.2f}%",
                dry_flag,
            ))

    def _update_metrics_table(self) -> None:
        self._metrics_tree.delete(*self._metrics_tree.get_children())
        if not self._trades:
            return

        df = pd.DataFrame(self._trades)
        groups = df.groupby(df.get("strategy", pd.Series(["All"] * len(df))))

        for strategy, group in groups:
            pnl_s = pd.Series(group["pnl_pct"].fillna(
                group.get("pnl", pd.Series([0] * len(group)))).tolist())
            equity = pd.Series([1.0])
            for r in pnl_s:
                equity = pd.concat(
                    [equity, pd.Series([float(equity.iloc[-1]) * (1 + float(r) / 100)])],
                    ignore_index=True)

            wr  = ind.win_rate(pnl_s) * 100
            sh  = ind.sharpe_ratio(pnl_s / 100)
            mdd = ind.max_drawdown(equity) * 100
            total_pnl = float(pnl_s.sum())

            pnl_col_tag = "win" if total_pnl >= 0 else "loss"
            self._metrics_tree.insert("", tk.END, tags=(pnl_col_tag,), values=(
                str(strategy),
                len(pnl_s),
                f"{wr:.1f}%",
                f"{total_pnl:+.2f}%",
                f"{sh:.3f}",
                f"{mdd:.2f}%",
            ))
        self._metrics_tree.tag_configure("win",  foreground=GREEN)
        self._metrics_tree.tag_configure("loss", foreground=RED)

    def _do_export(self) -> None:
        if not self._trades:
            from tkinter import messagebox
            messagebox.showinfo("No Data", "No trades to export.")
            return
        path = filedialog.asksaveasfilename(
            defaultextension=".csv",
            filetypes=[("CSV files", "*.csv"), ("All files", "*.*")],
            title="Export Trade History",
        )
        if not path:
            return
        self._on_export_csv(self._trades, path)


def _fmt4(v) -> str:
    try:
        return f"{float(v):,.4f}"
    except (TypeError, ValueError):
        return "—"
