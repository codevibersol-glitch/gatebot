"""gatebot/ui/tabs/trading.py — Manual order placement + orderbook + recent trades."""

import queue
import threading
import tkinter as tk
from tkinter import ttk, messagebox

from gatebot.config import DEFAULT_PAIRS, GREEN, RED
from gatebot.exchange.wrapper import ExchangeWrapper
from gatebot.ui.widgets.orderbook import OrderBookWidget
from gatebot.utils.formatting import fmt_price, fmt_qty, short_time


class TradingTab(ttk.Frame):
    def __init__(self, parent, exchange: ExchangeWrapper,
                 gui_queue: queue.Queue, **kwargs):
        super().__init__(parent, **kwargs)
        self._exchange  = exchange
        self._gui_queue = gui_queue

        # Form vars
        self._pair_var   = tk.StringVar(value="BTC/USDT")
        self._type_var   = tk.StringVar(value="market")
        self._side_var   = tk.StringVar(value="buy")
        self._amount_var = tk.StringVar(value="")
        self._price_var  = tk.StringVar(value="")
        self._sl_var     = tk.StringVar(value="")
        self._tp_var     = tk.StringVar(value="")

        self._build()

    def _build(self) -> None:
        self.columnconfigure(0, weight=1)
        self.columnconfigure(1, weight=2)
        self.rowconfigure(0, weight=1)

        # ── Left: Order Form ──────────────────────────────────────────
        lf = ttk.LabelFrame(self, text=" Place Order ", padding=12)
        lf.grid(row=0, column=0, sticky="nsew", padx=8, pady=8)
        lf.columnconfigure(1, weight=1)

        rows = [
            ("Pair",        self._pair_var,   "combobox"),
            ("Order Type",  self._type_var,   "radio:market,limit"),
            ("Side",        self._side_var,   "radio:buy,sell"),
            ("Amount",      self._amount_var, "entry"),
            ("Price",       self._price_var,  "entry"),
            ("Stop-Loss %", self._sl_var,     "entry"),
            ("Take-Profit %", self._tp_var,  "entry"),
        ]
        for i, (label, var, wtype) in enumerate(rows):
            ttk.Label(lf, text=label + ":").grid(row=i, column=0, sticky="w",
                                                   pady=4, padx=(0, 8))
            if wtype == "combobox":
                w = ttk.Combobox(lf, textvariable=var, values=DEFAULT_PAIRS,
                                 width=16, state="readonly")
                w.grid(row=i, column=1, sticky="ew", pady=4)
            elif wtype.startswith("radio:"):
                opts = wtype.split(":")[1].split(",")
                f = ttk.Frame(lf)
                f.grid(row=i, column=1, sticky="w", pady=4)
                for opt in opts:
                    ttk.Radiobutton(f, text=opt.capitalize(),
                                    variable=var, value=opt).pack(side="left", padx=4)
            else:
                ttk.Entry(lf, textvariable=var, width=18).grid(
                    row=i, column=1, sticky="ew", pady=4)

        # Buttons
        btn_row = ttk.Frame(lf)
        btn_row.grid(row=len(rows), column=0, columnspan=2, pady=(12, 0))
        ttk.Button(btn_row, text="Place Order", style="Green.TButton",
                   command=self._place_order).pack(side="left", padx=4)
        ttk.Button(btn_row, text="↻ Refresh Book",
                   command=self._refresh_book).pack(side="left", padx=4)

        # ── Right: Order Book + Recent Trades ─────────────────────────
        rf = ttk.Frame(self, style="Panel.TFrame")
        rf.grid(row=0, column=1, sticky="nsew", padx=8, pady=8)
        rf.rowconfigure(0, weight=1)
        rf.rowconfigure(1, weight=1)
        rf.columnconfigure(0, weight=1)

        self._ob = OrderBookWidget(rf, rows=10)
        self._ob.grid(row=0, column=0, sticky="nsew", padx=4, pady=4)

        trades_lf = ttk.LabelFrame(rf, text=" Recent Trades ", padding=6)
        trades_lf.grid(row=1, column=0, sticky="nsew", padx=4, pady=4)
        trades_lf.columnconfigure(0, weight=1)
        trades_lf.rowconfigure(0, weight=1)

        cols = ("time", "side", "price", "amount")
        self._trades_tv = ttk.Treeview(trades_lf, columns=cols,
                                       show="headings", height=8)
        for col, label, w in [("time", "Time", 80), ("side", "Side", 50),
                               ("price", "Price", 90), ("amount", "Amount", 90)]:
            self._trades_tv.heading(col, text=label)
            self._trades_tv.column(col, width=w, anchor="e" if col != "side" else "c")
        self._trades_tv.tag_configure("buy",  foreground=GREEN)
        self._trades_tv.tag_configure("sell", foreground=RED)
        self._trades_tv.grid(row=0, column=0, sticky="nsew")

    # ------------------------------------------------------------------ #
    def _place_order(self) -> None:
        pair   = self._pair_var.get()
        side   = self._side_var.get()
        otype  = self._type_var.get()
        amount = self._amount_var.get().strip()
        price  = self._price_var.get().strip()
        if not amount:
            messagebox.showwarning("Missing Amount", "Enter an amount.")
            return
        try:
            amt = float(amount)
            prc = float(price) if price else None
        except ValueError:
            messagebox.showerror("Invalid Input", "Amount/Price must be numeric.")
            return

        def worker():
            order = self._exchange.place_order(pair, side, otype, amt, prc)
            msg = f"Order placed: {side.upper()} {amt} {pair}" if order else "Order failed"
            self._gui_queue.put_nowait({"type": "log", "data": msg})
        threading.Thread(target=worker, daemon=True).start()

    def _refresh_book(self) -> None:
        pair = self._pair_var.get()
        def worker():
            ob     = self._exchange.fetch_order_book(pair, limit=12)
            trades = self._exchange.fetch_my_trades(pair, limit=10)
            self._gui_queue.put_nowait({
                "type": "order_book",
                "data": {"pair": pair, "ob": ob, "trades": trades}
            })
        threading.Thread(target=worker, daemon=True).start()

    def update_order_book(self, ob: dict, trades: list) -> None:
        self._ob.update(ob.get("bids", []), ob.get("asks", []))
        for item in self._trades_tv.get_children():
            self._trades_tv.delete(item)
        for t in trades[:10]:
            side = t.get("side", "")
            self._trades_tv.insert("", "end", tags=(side,), values=(
                short_time(t.get("datetime", "")[:19]),
                side.upper(),
                fmt_price(t.get("price", 0), 4),
                fmt_qty(t.get("amount", 0)),
            ))
