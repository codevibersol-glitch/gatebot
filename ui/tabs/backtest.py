"""
gatebot/ui/tabs/backtest.py
Backtest config + results + equity curve chart.
"""

import queue
import threading
import tkinter as tk
from tkinter import ttk

import pandas as pd
import matplotlib
matplotlib.use("TkAgg")
import matplotlib.pyplot as plt
from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg

from gatebot.config import (
    STRATEGIES, STRATEGY_PARAMS, DEFAULT_PAIRS, TIMEFRAMES,
    CHART_BG, CHART_GRID, ACCENT, GREEN, RED, FG_DIM, FG_MAIN,
)
from gatebot.exchange.wrapper import ExchangeWrapper
from gatebot.trading.strategies import get_strategy, strategy_names
from gatebot.trading.backtest import BacktestEngine
from gatebot.utils.formatting import fmt_pct, fmt_usd, fmt_price, fmt_qty


class BacktestTab(ttk.Frame):
    def __init__(self, parent, exchange: ExchangeWrapper,
                 gui_queue: queue.Queue, **kwargs):
        super().__init__(parent, **kwargs)
        self._exchange  = exchange
        self._gui_queue = gui_queue
        self._engine    = BacktestEngine()

        self._strategy_var = tk.StringVar(value="MA Crossover")
        self._pair_var     = tk.StringVar(value="BTC/USDT")
        self._tf_var       = tk.StringVar(value="1h")
        self._days_var     = tk.StringVar(value="30")
        self._capital_var  = tk.StringVar(value="1000")
        self._sl_var       = tk.StringVar(value="2.0")
        self._tp_var       = tk.StringVar(value="5.0")
        self._size_var     = tk.StringVar(value="10.0")
        self._trail_var    = tk.BooleanVar(value=False)
        self._trail_pct    = tk.StringVar(value="1.5")
        self._atr_var      = tk.BooleanVar(value=False)
        self._param_vars:  dict = {}
        self._param_frame: tk.Frame = None

        self._build()

    def _build(self) -> None:
        self.columnconfigure(0, weight=1)
        self.columnconfigure(1, weight=2)
        self.rowconfigure(0, weight=1)

        # ── Left: Config ──────────────────────────────────────────────
        lf = ttk.LabelFrame(self, text=" Backtest Configuration ", padding=12)
        lf.grid(row=0, column=0, sticky="nsew", padx=8, pady=8)
        lf.columnconfigure(1, weight=1)

        defs = [
            ("Strategy",        self._strategy_var, "combo",  strategy_names()),
            ("Pair",            self._pair_var,     "combo",  DEFAULT_PAIRS),
            ("Timeframe",       self._tf_var,       "combo",  TIMEFRAMES),
            ("Days",            self._days_var,     "entry",  None),
            ("Capital ($)",     self._capital_var,  "entry",  None),
            ("Stop-Loss %",     self._sl_var,       "entry",  None),
            ("Take-Profit %",   self._tp_var,       "entry",  None),
            ("Position Size %", self._size_var,     "entry",  None),
            ("Trailing %",      self._trail_pct,    "entry",  None),
        ]
        self._strat_cb_row = None
        for i, (label, var, wtype, opts) in enumerate(defs):
            ttk.Label(lf, text=label + ":").grid(row=i, column=0, sticky="w", pady=3, padx=(0,8))
            if wtype == "combo":
                cb = ttk.Combobox(lf, textvariable=var, values=opts, width=16, state="readonly")
                cb.grid(row=i, column=1, sticky="ew", pady=3)
                if label == "Strategy":
                    cb.bind("<<ComboboxSelected>>", lambda e: self._rebuild_params())
            else:
                ttk.Entry(lf, textvariable=var, width=14).grid(row=i, column=1, sticky="ew", pady=3)

        n = len(defs)
        chk_f = ttk.Frame(lf)
        chk_f.grid(row=n, column=0, columnspan=2, sticky="w", pady=4)
        ttk.Checkbutton(chk_f, text="Trailing Stop", variable=self._trail_var).pack(side="left", padx=(0,8))
        ttk.Checkbutton(chk_f, text="ATR-SL",        variable=self._atr_var).pack(side="left")

        self._param_frame = ttk.LabelFrame(lf, text=" Strategy Params ", padding=8)
        self._param_frame.grid(row=n+1, column=0, columnspan=2, sticky="ew", pady=6)
        self._rebuild_params()

        self._run_btn = ttk.Button(lf, text="▶  Run Backtest",
                                    style="Accent.TButton",
                                    command=self._run)
        self._run_btn.grid(row=n+2, column=0, columnspan=2, pady=(10, 0))

        # ── Right: Results ────────────────────────────────────────────
        rf = ttk.Frame(self)
        rf.grid(row=0, column=1, sticky="nsew", padx=8, pady=8)
        rf.rowconfigure(1, weight=1)
        rf.columnconfigure(0, weight=1)

        # Summary cards
        sum_f = ttk.Frame(rf, style="Panel.TFrame", padding=10)
        sum_f.grid(row=0, column=0, sticky="ew", pady=(0, 8))

        self._summary_vars: dict = {}
        summary_defs = [
            ("pnl",    "Total P&L"),
            ("wr",     "Win Rate"),
            ("tc",     "Trades"),
            ("sharpe", "Sharpe"),
            ("dd",     "Max DD"),
            ("pf",     "Profit Factor"),
        ]
        for i, (key, label) in enumerate(summary_defs):
            var = tk.StringVar(value="—")
            self._summary_vars[key] = var
            col = ttk.Frame(sum_f, style="Panel.TFrame")
            col.pack(side="left", expand=True, padx=8)
            ttk.Label(col, text=label, style="Panel.TLabel",
                      foreground=FG_DIM, font=("Consolas", 8)).pack()
            ttk.Label(col, textvariable=var, style="Panel.TLabel",
                      font=("Consolas", 12, "bold")).pack()

        # Equity curve
        eq_lf = ttk.LabelFrame(rf, text=" Equity Curve ", padding=4)
        eq_lf.grid(row=1, column=0, sticky="nsew", pady=(0, 6))
        eq_lf.rowconfigure(0, weight=1)
        eq_lf.columnconfigure(0, weight=1)

        self._eq_fig = plt.Figure(figsize=(6, 2.5), facecolor=CHART_BG)
        self._eq_ax  = self._eq_fig.add_subplot(111)
        self._eq_ax.set_facecolor(CHART_BG)
        self._eq_ax.tick_params(colors=FG_DIM, labelsize=7)
        for s in self._eq_ax.spines.values():
            s.set_edgecolor(CHART_GRID)
        self._eq_canvas = FigureCanvasTkAgg(self._eq_fig, master=eq_lf)
        self._eq_canvas.get_tk_widget().grid(row=0, column=0, sticky="nsew")

        # Trades table
        trades_lf = ttk.LabelFrame(rf, text=" Trades ", padding=4)
        trades_lf.grid(row=2, column=0, sticky="nsew")
        rf.rowconfigure(2, weight=1)
        trades_lf.rowconfigure(0, weight=1)
        trades_lf.columnconfigure(0, weight=1)

        t_cols = ("entry_t","exit_t","side","entry_p","exit_p","pnl","pnl_usd")
        self._trades_tv = ttk.Treeview(trades_lf, columns=t_cols, show="headings", height=8)
        for c, l, w in [("entry_t","Entry",120),("exit_t","Exit",120),("side","Side",45),
                         ("entry_p","E.Price",80),("exit_p","X.Price",80),
                         ("pnl","PnL %",70),("pnl_usd","PnL $",70)]:
            self._trades_tv.heading(c, text=l)
            self._trades_tv.column(c, width=w, anchor="e" if c not in ("entry_t","exit_t","side") else "w")
        self._trades_tv.tag_configure("win",  foreground=GREEN)
        self._trades_tv.tag_configure("loss", foreground=RED)
        sb = ttk.Scrollbar(trades_lf, orient="vertical", command=self._trades_tv.yview)
        self._trades_tv.configure(yscrollcommand=sb.set)
        self._trades_tv.grid(row=0, column=0, sticky="nsew")
        sb.grid(row=0, column=1, sticky="ns")

    def _rebuild_params(self) -> None:
        for w in self._param_frame.winfo_children():
            w.destroy()
        self._param_vars = {}
        name   = self._strategy_var.get()
        params = STRATEGY_PARAMS.get(name, [])
        for i, p in enumerate(params):
            ttk.Label(self._param_frame, text=p["label"] + ":").grid(
                row=i, column=0, sticky="w", padx=(0, 6), pady=2)
            if p["type"] == "choice":
                var = tk.StringVar(value=p["default"])
                ttk.Combobox(self._param_frame, textvariable=var,
                             values=p.get("choices", []), width=8,
                             state="readonly").grid(row=i, column=1, sticky="ew", pady=2)
            else:
                var = tk.StringVar(value=p["default"])
                ttk.Entry(self._param_frame, textvariable=var, width=10).grid(
                    row=i, column=1, sticky="ew", pady=2)
            self._param_vars[p["name"]] = var

    def _run(self) -> None:
        self._run_btn.configure(state="disabled", text="Running…")
        pair     = self._pair_var.get()
        tf       = self._tf_var.get()
        days     = int(self._days_var.get() or 30)
        capital  = float(self._capital_var.get() or 1000)
        sl       = float(self._sl_var.get() or 2.0)
        tp       = float(self._tp_var.get() or 5.0)
        size     = float(self._size_var.get() or 10.0)
        trail    = self._trail_var.get()
        tpct     = float(self._trail_pct.get() or 1.5)
        atr      = self._atr_var.get()
        params   = {k: v.get() for k, v in self._param_vars.items()}
        strategy_name = self._strategy_var.get()

        def worker():
            try:
                # Fetch bars (days × bars_per_day)
                tf_mins = {"1m":1,"3m":3,"5m":5,"15m":15,"30m":30,
                           "1h":60,"2h":120,"4h":240,"6h":360,"12h":720,"1d":1440}
                mins      = tf_mins.get(tf, 60)
                limit     = min(int(days * 24 * 60 / mins) + 50, 1000)
                df        = self._exchange.fetch_ohlcv(pair, tf, limit=limit)
                strategy  = get_strategy(strategy_name, params)
                result    = self._engine.run(
                    df, strategy,
                    initial_capital   = capital,
                    position_size_pct = size,
                    stop_loss_pct     = sl,
                    take_profit_pct   = tp,
                    trailing_stop     = trail,
                    trailing_pct      = tpct,
                    use_atr_stop      = atr,
                )
                self._gui_queue.put_nowait({"type": "backtest_done", "data": result})
            except Exception as e:
                self._gui_queue.put_nowait({"type": "backtest_done", "data": None})
                self._gui_queue.put_nowait({"type": "log", "data": f"[BACKTEST ERROR] {e}"})
        threading.Thread(target=worker, daemon=True).start()

    def show_result(self, result) -> None:
        self._run_btn.configure(state="normal", text="▶  Run Backtest")
        if result is None:
            return

        pnl_color = GREEN if result.pnl_pct >= 0 else RED

        self._summary_vars["pnl"].set(fmt_pct(result.pnl_pct))
        self._summary_vars["wr"].set(f"{result.win_rate:.1f}%")
        self._summary_vars["tc"].set(str(result.trade_count))
        self._summary_vars["sharpe"].set(f"{result.sharpe:.2f}")
        self._summary_vars["dd"].set(fmt_pct(result.max_drawdown))
        pf = result.profit_factor
        self._summary_vars["pf"].set("∞" if pf == float("inf") else f"{pf:.2f}")

        # Equity curve
        ax = self._eq_ax
        ax.cla()
        ax.set_facecolor(CHART_BG)
        eq = result.equity_curve
        if not eq.empty:
            ax.plot(range(len(eq)), eq.values, color=ACCENT, linewidth=1.2)
            ax.axhline(result.initial_capital, color=FG_DIM, linewidth=0.6, linestyle="--")
            ax.fill_between(range(len(eq)), result.initial_capital, eq.values,
                            where=(eq.values >= result.initial_capital),
                            alpha=0.15, color=GREEN)
            ax.fill_between(range(len(eq)), result.initial_capital, eq.values,
                            where=(eq.values < result.initial_capital),
                            alpha=0.15, color=RED)
        ax.tick_params(colors=FG_DIM, labelsize=6)
        for s in ax.spines.values():
            s.set_edgecolor(CHART_GRID)
        ax.grid(True, color=CHART_GRID, alpha=0.4, linewidth=0.4)
        self._eq_canvas.draw_idle()

        # Trades table
        for i in self._trades_tv.get_children():
            self._trades_tv.delete(i)
        for t in result.trades:
            tag = "win" if t.pnl_usd >= 0 else "loss"
            self._trades_tv.insert("", "end", tags=(tag,), values=(
                t.entry_time[:19], t.exit_time[:19], t.side.upper(),
                fmt_price(t.entry_price, 4), fmt_price(t.exit_price, 4),
                fmt_pct(t.pnl_pct), fmt_usd(t.pnl_usd),
            ))
