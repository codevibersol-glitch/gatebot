"""gatebot/ui/tabs/dashboard.py — Account balances + market stats overview."""

import queue
import threading
import tkinter as tk
from tkinter import ttk

from gatebot.config import ACCENT, GREEN, RED, FG_DIM
from gatebot.exchange.wrapper import ExchangeWrapper
from gatebot.utils.formatting import fmt_price, fmt_pct, fmt_qty, pct_color


class DashboardTab(ttk.Frame):
    def __init__(self, parent, exchange: ExchangeWrapper, gui_queue: queue.Queue,
                 pair_var: tk.StringVar, **kwargs):
        super().__init__(parent, **kwargs)
        self._exchange  = exchange
        self._gui_queue = gui_queue
        self._pair_var  = pair_var
        self._balance_rows: dict = {}
        self._stat_vars:    dict = {}
        self._build()

    def _build(self) -> None:
        self.columnconfigure(0, weight=1)
        self.columnconfigure(1, weight=1)
        self.rowconfigure(0, weight=1)

        # ── Left: Balances ────────────────────────────────────────────
        left = ttk.LabelFrame(self, text=" Account Balances ", padding=10)
        left.grid(row=0, column=0, sticky="nsew", padx=8, pady=8)
        left.rowconfigure(1, weight=1)
        left.columnconfigure(0, weight=1)

        ttk.Button(left, text="↻ Refresh", command=self._refresh_balance).grid(
            row=0, column=0, sticky="e", pady=(0, 6))

        cols = ("asset", "free", "used", "total")
        self._bal_tree = ttk.Treeview(left, columns=cols, show="headings", height=18)
        for col, label, width in [
            ("asset", "Asset", 70), ("free", "Free", 100),
            ("used", "Used", 100),  ("total", "Total", 110)
        ]:
            self._bal_tree.heading(col, text=label)
            self._bal_tree.column(col, width=width, anchor="e" if col != "asset" else "w")
        sb = ttk.Scrollbar(left, orient="vertical", command=self._bal_tree.yview)
        self._bal_tree.configure(yscrollcommand=sb.set)
        self._bal_tree.grid(row=1, column=0, sticky="nsew")
        sb.grid(row=1, column=1, sticky="ns")

        # ── Right: Market Stats ────────────────────────────────────────
        right = ttk.LabelFrame(self, text=" Market Stats ", padding=10)
        right.grid(row=0, column=1, sticky="nsew", padx=8, pady=8)
        right.columnconfigure(1, weight=1)

        stat_defs = [
            ("pair",       "Pair"),
            ("price",      "Last Price"),
            ("change",     "24h Change"),
            ("high",       "24h High"),
            ("low",        "24h Low"),
            ("volume",     "24h Volume"),
            ("bid",        "Best Bid"),
            ("ask",        "Best Ask"),
        ]
        for i, (key, label) in enumerate(stat_defs):
            var = tk.StringVar(value="—")
            self._stat_vars[key] = var
            ttk.Label(right, text=label + ":", style="Dim.TLabel").grid(
                row=i, column=0, sticky="w", pady=4, padx=(0, 12))
            lbl = ttk.Label(right, textvariable=var, font=("Consolas", 11, "bold"))
            lbl.grid(row=i, column=1, sticky="e", pady=4)
            if key == "change":
                self._change_lbl = lbl

        ttk.Button(right, text="↻ Refresh Stats",
                   command=self._refresh_stats).grid(
            row=len(stat_defs), column=0, columnspan=2, pady=(16, 0))

    # ------------------------------------------------------------------ #
    #  REFRESH METHODS (called from app or button)                         #
    # ------------------------------------------------------------------ #

    def refresh(self) -> None:
        """Called by app refresh thread."""
        self._refresh_balance()
        self._refresh_stats()

    def _refresh_balance(self) -> None:
        def worker():
            data = self._exchange.fetch_balance()
            self._gui_queue.put_nowait({"type": "balance", "data": data})
        threading.Thread(target=worker, daemon=True).start()

    def _refresh_stats(self) -> None:
        pair = self._pair_var.get()
        def worker():
            t = self._exchange.fetch_ticker(pair)
            self._gui_queue.put_nowait({"type": "ticker_dash", "data": {"pair": pair, "ticker": t}})
        threading.Thread(target=worker, daemon=True).start()

    def update_balance(self, data: dict) -> None:
        for item in self._bal_tree.get_children():
            self._bal_tree.delete(item)
        for asset, vals in sorted(data.items()):
            self._bal_tree.insert("", "end", values=(
                asset,
                fmt_qty(vals["free"]),
                fmt_qty(vals["used"]),
                fmt_qty(vals["total"]),
            ))

    def update_ticker(self, pair: str, ticker: dict) -> None:
        if not ticker:
            return
        pct = ticker.get("percentage") or 0.0
        self._stat_vars["pair"].set(pair)
        self._stat_vars["price"].set(fmt_price(ticker.get("last", 0), 4))
        self._stat_vars["change"].set(fmt_pct(pct))
        self._stat_vars["high"].set(fmt_price(ticker.get("high", 0), 4))
        self._stat_vars["low"].set(fmt_price(ticker.get("low", 0), 4))
        self._stat_vars["volume"].set(f"{ticker.get('baseVolume', 0):,.2f}")
        self._stat_vars["bid"].set(fmt_price(ticker.get("bid", 0), 4))
        self._stat_vars["ask"].set(fmt_price(ticker.get("ask", 0), 4))
        self._change_lbl.configure(foreground=pct_color(pct))
