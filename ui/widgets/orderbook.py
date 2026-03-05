"""gatebot/ui/widgets/orderbook.py — Live order book widget (bids + asks Treeview)."""

import tkinter as tk
from tkinter import ttk
from gatebot.config import BG_MID, GREEN, RED, FG_DIM, ACCENT, FONT_MONO_S, FONT_BOLD


class OrderBookWidget(ttk.Frame):
    """Two side-by-side Treeviews: Asks (top) and Bids (bottom)."""

    def __init__(self, parent, rows: int = 10, **kwargs):
        super().__init__(parent, **kwargs)
        self._rows = rows
        self._build()

    def _build(self) -> None:
        self.columnconfigure(0, weight=1)
        self.columnconfigure(1, weight=1)

        # ── ASKS ──────────────────────────────────────────────────────
        asks_lbl = ttk.Label(self, text="ASKS", style="Accent.TLabel")
        asks_lbl.grid(row=0, column=0, sticky="w", padx=4)
        bids_lbl = ttk.Label(self, text="BIDS", style="Accent.TLabel")
        bids_lbl.grid(row=0, column=1, sticky="w", padx=4)

        self._asks_tree = self._make_tree(row=1, col=0, fg=RED)
        self._bids_tree = self._make_tree(row=1, col=1, fg=GREEN)

    def _make_tree(self, row: int, col: int, fg: str) -> ttk.Treeview:
        frame = ttk.Frame(self, style="Panel.TFrame")
        frame.grid(row=row, column=col, sticky="nsew", padx=2, pady=2)

        cols = ("price", "amount", "total")
        tv = ttk.Treeview(frame, columns=cols, show="headings",
                          height=self._rows, selectmode="none")
        tv.heading("price",  text="Price")
        tv.heading("amount", text="Amount")
        tv.heading("total",  text="Total")
        tv.column("price",  width=90,  anchor="e")
        tv.column("amount", width=80,  anchor="e")
        tv.column("total",  width=80,  anchor="e")

        sb = ttk.Scrollbar(frame, orient="vertical", command=tv.yview)
        tv.configure(yscrollcommand=sb.set)
        tv.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")

        tv.tag_configure("row", foreground=fg)
        return tv

    def update(self, bids: list, asks: list) -> None:
        """Update both sides. Each entry is [price, amount]."""
        self._fill(self._asks_tree, asks, reverse=True)
        self._fill(self._bids_tree, bids, reverse=False)

    def _fill(self, tv: ttk.Treeview, entries: list, reverse: bool) -> None:
        for item in tv.get_children():
            tv.delete(item)
        data = list(reversed(entries)) if reverse else entries
        running = 0.0
        for price, amount in data[:self._rows]:
            running += price * amount
            tv.insert("", "end",
                      values=(f"{price:.4f}", f"{amount:.4f}", f"{running:.2f}"),
                      tags=("row",))
