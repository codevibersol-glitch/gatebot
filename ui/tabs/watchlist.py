"""
gatebot/ui/tabs/watchlist.py
Live watchlist: Pair / Price / 24h% / Volume / Signal column.
Refreshes every WATCHLIST_REFRESH seconds. Computes last strategy signal.
"""

import queue
import threading
import tkinter as tk
from tkinter import ttk

from gatebot.config import (
    WATCHLIST_DEFAULT, WATCHLIST_REFRESH, DEFAULT_PAIRS,
    GREEN, RED, FG_DIM, ACCENT,
)
from gatebot.exchange.wrapper import ExchangeWrapper
from gatebot.trading.strategies import get_strategy
from gatebot.utils.formatting import fmt_price, fmt_pct, pct_color


_SIGNAL_COLOR = {"buy": GREEN, "sell": RED, "—": FG_DIM}


class WatchlistTab(ttk.Frame):
    def __init__(self, parent, exchange: ExchangeWrapper,
                 gui_queue: queue.Queue, **kwargs):
        super().__init__(parent, **kwargs)
        self._exchange    = exchange
        self._gui_queue   = gui_queue
        self._pairs:  list = list(WATCHLIST_DEFAULT)
        self._timer:  object = None
        self._strategy_var = tk.StringVar(value="MA Crossover")
        self._build()

    def _build(self) -> None:
        self.rowconfigure(1, weight=1)
        self.columnconfigure(0, weight=1)

        # ── Toolbar ───────────────────────────────────────────────────
        bar = ttk.Frame(self, padding=(8, 6))
        bar.grid(row=0, column=0, sticky="ew")

        ttk.Label(bar, text="Signal strategy:").pack(side="left", padx=(0, 6))
        from gatebot.trading.strategies import strategy_names
        strat_cb = ttk.Combobox(bar, textvariable=self._strategy_var,
                                values=strategy_names(), width=18, state="readonly")
        strat_cb.pack(side="left")

        ttk.Button(bar, text="↻ Refresh Now",
                   command=self._do_refresh).pack(side="left", padx=8)
        self._last_update = ttk.Label(bar, text="", style="Dim.TLabel")
        self._last_update.pack(side="right", padx=8)

        # ── Pair management ───────────────────────────────────────────
        ttk.Label(bar, text="Add pair:").pack(side="left", padx=(16, 4))
        self._add_var = tk.StringVar()
        add_cb = ttk.Combobox(bar, textvariable=self._add_var,
                              values=DEFAULT_PAIRS, width=12, state="readonly")
        add_cb.pack(side="left")
        ttk.Button(bar, text="+", command=self._add_pair, width=3).pack(side="left", padx=2)
        ttk.Button(bar, text="−", command=self._remove_pair, width=3).pack(side="left")

        # ── Treeview ──────────────────────────────────────────────────
        cols = ("pair", "price", "change", "volume", "bid", "ask", "signal")
        self._tv = ttk.Treeview(self, columns=cols, show="headings",
                                selectmode="browse")
        self._tv.grid(row=1, column=0, sticky="nsew", padx=8, pady=4)

        headers = [("pair", "Pair", 110), ("price", "Price", 110),
                   ("change", "24h %", 80),  ("volume", "Volume", 110),
                   ("bid", "Bid", 100),      ("ask", "Ask", 100),
                   ("signal", "Signal", 70)]
        for col, label, width in headers:
            self._tv.heading(col, text=label,
                             command=lambda c=col: self._sort(c))
            self._tv.column(col, width=width,
                            anchor="e" if col != "pair" else "w")

        self._tv.tag_configure("buy",     foreground=GREEN)
        self._tv.tag_configure("sell",    foreground=RED)
        self._tv.tag_configure("neutral", foreground=FG_DIM)
        self._tv.tag_configure("pos",     foreground=GREEN)
        self._tv.tag_configure("neg",     foreground=RED)

        sb = ttk.Scrollbar(self, orient="vertical", command=self._tv.yview)
        self._tv.configure(yscrollcommand=sb.set)
        sb.grid(row=1, column=1, sticky="ns", pady=4)

        # Populate initial rows
        for pair in self._pairs:
            self._tv.insert("", "end", iid=pair,
                            values=(pair, "…", "…", "…", "…", "…", "—"))

        self._schedule_refresh()

    # ------------------------------------------------------------------ #
    #  REFRESH LOGIC                                                       #
    # ------------------------------------------------------------------ #

    def _schedule_refresh(self) -> None:
        self._timer = self.after(WATCHLIST_REFRESH * 1000, self._scheduled)

    def _scheduled(self) -> None:
        self._do_refresh()
        self._schedule_refresh()

    def _do_refresh(self) -> None:
        pairs    = list(self._pairs)
        strategy = self._strategy_var.get()
        def worker():
            tickers = self._exchange.fetch_tickers(pairs)
            signals = {}
            for pair in pairs:
                try:
                    df  = self._exchange.fetch_ohlcv(pair, "1h", limit=100)
                    sig = get_strategy(strategy, {}).signal(df)
                    signals[pair] = sig.get("action") or "—"
                except Exception:
                    signals[pair] = "—"
            self._gui_queue.put_nowait({
                "type": "watchlist_update",
                "data": {"tickers": tickers, "signals": signals}
            })
        threading.Thread(target=worker, daemon=True).start()

    def update_data(self, tickers: dict, signals: dict) -> None:
        import datetime
        for pair in self._pairs:
            t = tickers.get(pair, {})
            sig = signals.get(pair, "—")
            pct = t.get("percentage") or 0.0
            tag = sig if sig in ("buy", "sell") else "neutral"
            pct_tag = "pos" if pct >= 0 else "neg"

            vals = (
                pair,
                fmt_price(t.get("last", 0), 4),
                fmt_pct(pct),
                f"{t.get('baseVolume', 0):,.0f}",
                fmt_price(t.get("bid", 0), 4),
                fmt_price(t.get("ask", 0), 4),
                sig.upper() if sig != "—" else "—",
            )
            if self._tv.exists(pair):
                self._tv.item(pair, values=vals, tags=(tag,))
        self._last_update.configure(
            text=datetime.datetime.now().strftime("Updated %H:%M:%S"))

    def _add_pair(self) -> None:
        pair = self._add_var.get()
        if pair and pair not in self._pairs:
            self._pairs.append(pair)
            self._tv.insert("", "end", iid=pair,
                            values=(pair, "…", "…", "…", "…", "…", "—"))

    def _remove_pair(self) -> None:
        sel = self._tv.selection()
        if sel:
            pair = sel[0]
            self._pairs.remove(pair)
            self._tv.delete(pair)

    def _sort(self, col: str) -> None:
        data = [(self._tv.set(k, col), k) for k in self._tv.get_children("")]
        try:
            data.sort(key=lambda x: float(x[0].replace(",", "").replace("%", "")), reverse=True)
        except ValueError:
            data.sort()
        for i, (_, k) in enumerate(data):
            self._tv.move(k, "", i)
