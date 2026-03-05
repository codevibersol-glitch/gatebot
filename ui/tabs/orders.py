"""gatebot/ui/tabs/orders.py — Open orders / history / trades / positions (nested tabs)."""

import queue
import threading
import tkinter as tk
from tkinter import ttk, messagebox

from gatebot.exchange.wrapper import ExchangeWrapper
from gatebot.utils.formatting import fmt_price, fmt_qty, short_time


class OrdersTab(ttk.Frame):
    def __init__(self, parent, exchange: ExchangeWrapper,
                 gui_queue: queue.Queue, **kwargs):
        super().__init__(parent, **kwargs)
        self._exchange  = exchange
        self._gui_queue = gui_queue
        self._build()

    def _build(self) -> None:
        self.rowconfigure(0, weight=1)
        self.columnconfigure(0, weight=1)
        nb = ttk.Notebook(self)
        nb.grid(row=0, column=0, sticky="nsew", padx=4, pady=4)

        self._open_tv   = self._make_sub(nb, "Open Orders",
            [("id","ID",80),("pair","Pair",90),("type","Type",70),
             ("side","Side",50),("amount","Amount",90),("price","Price",90),("status","Status",70)])
        self._hist_tv   = self._make_sub(nb, "Order History",
            [("id","ID",80),("pair","Pair",90),("type","Type",70),("side","Side",50),
             ("amount","Amount",90),("price","Price",90),("status","Status",70),("time","Time",130)])
        self._trades_tv = self._make_sub(nb, "Trade History",
            [("id","ID",80),("pair","Pair",90),("side","Side",50),("price","Price",90),
             ("amount","Amount",90),("fee","Fee",70),("time","Time",130)])
        self._pos_tv    = self._make_sub(nb, "Positions",
            [("symbol","Symbol",100),("side","Side",50),("size","Size",90),
             ("entry","Entry",90),("mark","Mark",90),("pnl","PnL",90)])

        # Action buttons on Open Orders tab - use grid instead of pack
        of = nb.nametowidget(nb.tabs()[0])
        of.rowconfigure(1, weight=0)  # Button row
        btn_f = ttk.Frame(of)
        btn_f.grid(row=1, column=0, sticky="ew", pady=4)
        btn_f.columnconfigure(2, weight=1)  # Spacer
        ttk.Button(btn_f, text="Cancel Selected", style="Red.TButton",
                   command=self._cancel_selected).grid(row=0, column=0, padx=2)
        ttk.Button(btn_f, text="Cancel All", style="Red.TButton",
                   command=self._cancel_all).grid(row=0, column=1, padx=2)
        ttk.Button(btn_f, text="↻ Refresh All",
                   command=self._refresh_all).grid(row=0, column=3, padx=2)

    def _make_sub(self, nb: ttk.Notebook, title: str, col_defs: list) -> ttk.Treeview:
        frame = ttk.Frame(nb)
        nb.add(frame, text=f" {title} ")
        frame.rowconfigure(0, weight=1)  # Treeview
        frame.rowconfigure(1, weight=0)  # Button row
        frame.columnconfigure(0, weight=1)
        cols = [c[0] for c in col_defs]
        tv = ttk.Treeview(frame, columns=cols, show="headings")
        for cid, label, width in col_defs:
            tv.heading(cid, text=label)
            tv.column(cid, width=width, anchor="e" if cid not in ("id","pair","symbol","type","side","status") else "w")
        sb = ttk.Scrollbar(frame, orient="vertical", command=tv.yview)
        tv.configure(yscrollcommand=sb.set)
        tv.grid(row=0, column=0, sticky="nsew")
        sb.grid(row=0, column=1, sticky="ns")
        return tv

    def _fill(self, tv: ttk.Treeview, rows: list) -> None:
        for i in tv.get_children():
            tv.delete(i)
        for row in rows:
            tv.insert("", "end", values=row)

    # ------------------------------------------------------------------ #
    def _refresh_all(self) -> None:
        def worker():
            open_o  = self._exchange.fetch_open_orders()
            hist    = self._exchange.fetch_order_history(limit=50)
            trades  = self._exchange.fetch_my_trades(limit=50)
            pos     = self._exchange.fetch_positions()
            self._gui_queue.put_nowait({
                "type": "orders_all",
                "data": {"open": open_o, "hist": hist, "trades": trades, "positions": pos}
            })
        threading.Thread(target=worker, daemon=True).start()

    def _cancel_selected(self) -> None:
        sel = self._open_tv.selection()
        if not sel:
            return
        vals  = self._open_tv.item(sel[0], "values")
        oid   = vals[0]
        pair  = vals[1]
        if messagebox.askyesno("Cancel Order", f"Cancel order {oid}?"):
            def worker():
                ok = self._exchange.cancel_order(oid, pair)
                msg = f"Cancelled {oid}" if ok else f"Failed to cancel {oid}"
                self._gui_queue.put_nowait({"type": "log", "data": msg})
                self._refresh_all()
            threading.Thread(target=worker, daemon=True).start()

    def _cancel_all(self) -> None:
        items = self._open_tv.get_children()
        if not items:
            return
        if not messagebox.askyesno("Cancel All", f"Cancel {len(items)} orders?"):
            return
        def worker():
            for item in items:
                vals = self._open_tv.item(item, "values")
                self._exchange.cancel_order(vals[0], vals[1])
            self._refresh_all()
        threading.Thread(target=worker, daemon=True).start()

    def update_all(self, open_o, hist, trades, positions) -> None:
        self._fill(self._open_tv, [
            (o.get("id",""), o.get("symbol",""), o.get("type",""),
             o.get("side","").upper(), fmt_qty(o.get("amount",0)),
             fmt_price(o.get("price",0),4), o.get("status",""))
            for o in open_o
        ])
        self._fill(self._hist_tv, [
            (o.get("id",""), o.get("symbol",""), o.get("type",""),
             o.get("side","").upper(), fmt_qty(o.get("amount",0)),
             fmt_price(o.get("price",0),4), o.get("status",""),
             short_time(str(o.get("datetime",""))[:19]))
            for o in hist
        ])
        self._fill(self._trades_tv, [
            (t.get("id",""), t.get("symbol",""), t.get("side","").upper(),
             fmt_price(t.get("price",0),4), fmt_qty(t.get("amount",0)),
             fmt_qty(t.get("fee",{}).get("cost",0) if isinstance(t.get("fee"),dict) else 0),
             short_time(str(t.get("datetime",""))[:19]))
            for t in trades
        ])
        self._fill(self._pos_tv, [
            (p.get("symbol",""), p.get("side",""), fmt_qty(p.get("contracts",0)),
             fmt_price(p.get("entryPrice",0),4), fmt_price(p.get("markPrice",0),4),
             fmt_price(p.get("unrealizedPnl",0),4))
            for p in positions
        ])
