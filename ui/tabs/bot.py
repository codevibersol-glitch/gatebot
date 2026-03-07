"""
gatebot/ui/tabs/bot.py
Automated multi-pair scanner + trader UI.
Set-it-and-forget-it: scans all pairs, picks top 3, auto-trades, rescans on close.
"""

import queue
import threading
import time
import logging
import tkinter as tk
from tkinter import ttk, messagebox

from gatebot.exchange.wrapper import ExchangeWrapper
from gatebot.trading.engine import BotEngine, BotConfig
from gatebot.trading.scanner import AutoScanner, ScanResult
from gatebot.ui.style import (
    BG, BG_PANEL, BG_INPUT, GREEN_HI, GREEN_MID, GREEN_DIM,
    RED_HI, YELLOW_HI, WHITE_DIM, CYAN_HI, FONT_SMALL, FONT_MONO,
)
from gatebot import config
from gatebot.state import AppState

logger = logging.getLogger("gatebot.bot_tab")

_SCAN_ANIM = ["░▒▓█▓▒░", "▒▓█▓▒░▒", "▓█▓▒░▒▓", "█▓▒░▒▓█", "▓▒░▒▓█▓"]
_SCAN_ANIM_IDX = 0


class BotTab:
    """
    Automated bot tab:
    [A] Config row (amount, SL, TP, min-volume) + control buttons
    [B] Scan results treeview (ranked pairs)
    [C] Status bar (positions N/3, uptime, session PnL, stats)
    [D] Open positions — 3 side-by-side live cards
    [E] Trade history treeview (last 50 closed trades)
    """

    def __init__(
        self,
        parent: ttk.Notebook,
        exchange: ExchangeWrapper,
        gui_queue: queue.Queue,
        app_state: AppState = None,
    ) -> None:
        self.exchange = exchange
        self.gui_queue = gui_queue
        self.app_state = app_state
        self.frame = ttk.Frame(parent)

        # Engine + scanner
        self._engine: BotEngine = None
        self._scanner: AutoScanner = None
        self._last_scan: ScanResult = None
        self._is_running: bool = False
        self._scanning: bool = False
        self._scan_lock = threading.Lock()
        self._price_stop: threading.Event = threading.Event()

        # Slot management: 3 fixed slots, each holds one position
        self._slot_symbols: list = [None, None, None]  # symbol or None per slot
        self._slot_data: list = [{}, {}, {}]           # position data per slot

        # Stats
        self._start_time: float = None
        self._session_pnl: float = 0.0
        self._win_count: int = 0
        self._loss_count: int = 0

        # Trade history (last 50)
        self._trade_history: list = []

        self._build()
        self._start_clock()
        self._start_scan_anim()

    # ================================================================== #
    # BUILD
    # ================================================================== #

    def _build(self) -> None:
        outer = tk.Frame(self.frame, bg=BG)
        outer.pack(fill="both", expand=True, padx=12, pady=8)

        self._build_config_row(outer)
        self._build_scan_results(outer)
        self._build_status_bar(outer)
        self._build_position_cards(outer)
        self._build_trade_history(outer)

    # ── [A] Config row ────────────────────────────────────────────────────

    def _build_config_row(self, parent: tk.Frame) -> None:
        tk.Label(
            parent,
            text="━━━━━━━━━━  AUTO SCANNER & TRADER  ━━━━━━━━━━",
            fg=GREEN_MID, bg=BG, font=("Courier", 10, "bold"),
        ).pack(pady=(0, 6))

        cfg_frame = tk.Frame(parent, bg=BG_PANEL,
                             highlightbackground=GREEN_DIM, highlightthickness=1)
        cfg_frame.pack(fill="x", pady=(0, 6))

        row1 = tk.Frame(cfg_frame, bg=BG_PANEL)
        row1.pack(fill="x", padx=10, pady=8)

        def _lbl(parent, text):
            tk.Label(parent, text=text, fg=GREEN_MID, bg=BG_PANEL,
                     font=("Courier", 9)).pack(side="left", padx=(14, 2))

        def _entry(parent, default, width=8):
            e = tk.Entry(parent, width=width, bg=BG_INPUT, fg=GREEN_HI,
                         insertbackground=GREEN_HI, font=FONT_MONO,
                         relief="flat", highlightbackground=GREEN_DIM,
                         highlightthickness=1)
            e.insert(0, default)
            e.pack(side="left", padx=(0, 6))
            return e

        _lbl(row1, "AMOUNT $")
        self._amount_entry = _entry(row1, str(config.AUTO_DEFAULT_AMOUNT_USD), width=7)

        _lbl(row1, "STOP LOSS %")
        self._sl_entry = _entry(row1, str(config.AUTO_DEFAULT_SL_PCT), width=6)

        _lbl(row1, "TAKE PROFIT %")
        self._tp_entry = _entry(row1, str(config.AUTO_DEFAULT_TP_PCT), width=6)

        _lbl(row1, "MIN VOL 24H $")
        self._minvol_var = tk.StringVar(value="50k")
        vol_options = ["10k", "50k", "100k", "500k", "1M"]
        vol_map = {"10k": 10_000, "50k": 50_000, "100k": 100_000, "500k": 500_000, "1M": 1_000_000}
        self._vol_map = vol_map
        vol_cb = ttk.Combobox(row1, textvariable=self._minvol_var,
                              values=vol_options, width=6, state="readonly",
                              font=FONT_MONO)
        vol_cb.pack(side="left", padx=(0, 6))

        _lbl(row1, "MAX POSITIONS")
        self._maxpos_lbl = tk.Label(row1, text="3", fg=WHITE_DIM, bg=BG_PANEL,
                                    font=("Courier", 10, "bold"))
        self._maxpos_lbl.pack(side="left", padx=(0, 14))

        _lbl(row1, "MARKET")
        self._market_var = tk.StringVar(value="SPOT")
        market_cb = ttk.Combobox(row1, textvariable=self._market_var,
                                  values=["SPOT", "FUTURES"], width=8,
                                  state="readonly", font=FONT_MONO)
        market_cb.pack(side="left", padx=(0, 6))

        _lbl(row1, "LEVERAGE")
        self._leverage_entry = _entry(row1, str(config.AUTO_DEFAULT_LEVERAGE), width=4)
        self._leverage_hint = tk.Label(row1, text="(futures only)",
                                       fg=GREEN_DIM, bg=BG_PANEL,
                                       font=("Courier", 8))
        self._leverage_hint.pack(side="left", padx=(0, 6))

        # Buttons
        row2 = tk.Frame(cfg_frame, bg=BG_PANEL)
        row2.pack(fill="x", padx=10, pady=(0, 8))

        self._start_btn = tk.Button(
            row2, text="[ ▶  START AUTO BOT ]",
            fg=GREEN_HI, bg=BG_PANEL,
            activebackground=GREEN_DIM, activeforeground=GREEN_HI,
            font=("Courier", 12, "bold"), relief="flat", bd=1,
            highlightbackground=GREEN_MID, highlightthickness=1,
            padx=14, pady=6, command=self.start_bot,
        )
        self._start_btn.pack(side="left", padx=(0, 8))

        self._stop_btn = tk.Button(
            row2, text="[ ■  STOP BOT ]",
            fg=RED_HI, bg=BG_PANEL,
            activebackground="#1a0000", activeforeground=RED_HI,
            font=("Courier", 12, "bold"), relief="flat", bd=1,
            highlightbackground="#550000", highlightthickness=1,
            padx=14, pady=6, command=self.stop_bot, state="disabled",
        )
        self._stop_btn.pack(side="left", padx=(0, 8))

        self._rescan_btn = tk.Button(
            row2, text="[ ↺  FORCE RESCAN ]",
            fg=YELLOW_HI, bg=BG_PANEL,
            activebackground="#1a1400", activeforeground=YELLOW_HI,
            font=("Courier", 11, "bold"), relief="flat", bd=1,
            highlightbackground="#555500", highlightthickness=1,
            padx=12, pady=6, command=self._force_rescan, state="disabled",
        )
        self._rescan_btn.pack(side="left", padx=(0, 8))

        self._sync_btn = tk.Button(
            row2, text="[ ⟳  SYNC WALLET ]",
            fg=GREEN_MID, bg=BG_PANEL,
            activebackground="#001a00", activeforeground=GREEN_HI,
            font=("Courier", 11, "bold"), relief="flat", bd=1,
            highlightbackground=GREEN_DIM, highlightthickness=1,
            padx=12, pady=6, command=self._sync_wallet,
        )
        self._sync_btn.pack(side="left", padx=(0, 8))

        # 1h HTF trend filter toggle
        self._htf_var = tk.BooleanVar(value=False)
        tk.Checkbutton(
            row2, text="1H TREND FILTER",
            variable=self._htf_var,
            fg=GREEN_DIM, bg=BG_PANEL,
            activebackground=BG_PANEL, activeforeground=GREEN_HI,
            selectcolor=BG_INPUT,
            font=("Courier", 9), relief="flat",
        ).pack(side="left", padx=(14, 0))

        # Note label
        tk.Label(
            cfg_frame, 
            text="ℹ Product type can be switched anytime — affects new positions only",
            fg=GREEN_DIM, bg=BG, font=FONT_SMALL
        ).pack(pady=(4, 0))

    # ── [B] Scan results treeview ─────────────────────────────────────────

    def _build_scan_results(self, parent: tk.Frame) -> None:
        tk.Label(
            parent,
            text="━━━━━━━━━━  SCAN RESULTS  ━━━━━━━━━━",
            fg=GREEN_MID, bg=BG, font=("Courier", 10, "bold"),
        ).pack(pady=(8, 4))

        # ── Live scanning progress row ────────────────────────────────────
        prog_frame = tk.Frame(parent, bg=BG_PANEL,
                              highlightbackground=GREEN_DIM, highlightthickness=1)
        prog_frame.pack(fill="x", pady=(0, 4))

        prog_inner = tk.Frame(prog_frame, bg=BG_PANEL)
        prog_inner.pack(fill="x", padx=10, pady=6)

        # Phase label (IDLE / SCANNING / COMPLETE)
        self._scan_phase_lbl = tk.Label(
            prog_inner, text="■ IDLE",
            fg=GREEN_DIM, bg=BG_PANEL, font=("Courier", 10, "bold"), width=12, anchor="w",
        )
        self._scan_phase_lbl.pack(side="left")

        # Progress bar
        self._scan_progress = ttk.Progressbar(
            prog_inner, orient="horizontal", mode="determinate", length=260,
        )
        self._scan_progress.pack(side="left", padx=(8, 8))

        # Pair counter
        self._scan_count_lbl = tk.Label(
            prog_inner, text="0 / 0",
            fg=GREEN_DIM, bg=BG_PANEL, font=("Courier", 9), width=8, anchor="w",
        )
        self._scan_count_lbl.pack(side="left")

        # Currently scanning symbol
        self._scan_current_lbl = tk.Label(
            prog_inner, text="",
            fg=YELLOW_HI, bg=BG_PANEL, font=("Courier", 9), anchor="w",
        )
        self._scan_current_lbl.pack(side="left", padx=(10, 0))

        # ── Results treeview ──────────────────────────────────────────────
        scan_frame = tk.Frame(parent, bg=BG_PANEL,
                              highlightbackground=GREEN_DIM, highlightthickness=1)
        scan_frame.pack(fill="x", pady=(0, 6))

        cols = ("#", "PAIR", "SCORE", "VOTES", "CONF%", "ADX", "1H✓", "VOL 24H", "STRATEGIES", "STATUS")
        self._scan_tree = ttk.Treeview(
            scan_frame, columns=cols, show="headings", height=8,
        )
        widths = [30, 110, 60, 60, 60, 50, 45, 90, 280, 100]
        for col, w in zip(cols, widths):
            self._scan_tree.heading(col, text=col, anchor="w")
            self._scan_tree.column(col, width=w, anchor="w", stretch=False)

        self._scan_tree.tag_configure("selected",  foreground=GREEN_HI,  background="#001a00")
        self._scan_tree.tag_configure("available", foreground=GREEN_DIM,  background=BG_PANEL)
        self._scan_tree.tag_configure("scanning",  foreground=YELLOW_HI, background="#1a1400")
        self._scan_tree.tag_configure("rejected",  foreground=RED_HI,    background="#1a0000")

        sb = ttk.Scrollbar(scan_frame, orient="vertical", command=self._scan_tree.yview)
        self._scan_tree.configure(yscrollcommand=sb.set)
        self._scan_tree.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")

        # Summary line below table
        self._scan_status_lbl = tk.Label(
            parent,
            text="Waiting to start...",
            fg=GREEN_DIM, bg=BG, font=("Courier", 9),
        )
        self._scan_status_lbl.pack(pady=(0, 2))

        # Row counter for live insertion
        self._scan_live_rows: dict = {}   # symbol -> iid in treeview
        self._scan_live_count: int = 0

    # ── [C] Status bar ────────────────────────────────────────────────────

    def _build_status_bar(self, parent: tk.Frame) -> None:
        tk.Label(
            parent,
            text="━━━━━━━━━━  BOT STATUS  ━━━━━━━━━━",
            fg=GREEN_MID, bg=BG, font=("Courier", 10, "bold"),
        ).pack(pady=(6, 4))

        bar = tk.Frame(parent, bg=BG_PANEL,
                       highlightbackground=GREEN_DIM, highlightthickness=1)
        bar.pack(fill="x", pady=(0, 6))

        row = tk.Frame(bar, bg=BG_PANEL)
        row.pack(fill="x", padx=10, pady=6)

        self._bot_status_lbl = tk.Label(
            row, text="■ BOT IDLE",
            fg=GREEN_DIM, bg=BG_PANEL, font=("Courier", 11, "bold"),
        )
        self._bot_status_lbl.pack(side="left", padx=(0, 20))

        self._pos_count_lbl = tk.Label(
            row, text="Positions: 0/3",
            fg=GREEN_MID, bg=BG_PANEL, font=FONT_MONO,
        )
        self._pos_count_lbl.pack(side="left", padx=(0, 20))

        self._uptime_lbl = tk.Label(
            row, text="Uptime: --:--:--",
            fg=GREEN_DIM, bg=BG_PANEL, font=FONT_MONO,
        )
        self._uptime_lbl.pack(side="left", padx=(0, 20))

        row2 = tk.Frame(bar, bg=BG_PANEL)
        row2.pack(fill="x", padx=10, pady=(0, 6))

        self._pnl_lbl = tk.Label(
            row2, text="Session PnL: $0.00",
            fg=GREEN_MID, bg=BG_PANEL, font=FONT_MONO,
        )
        self._pnl_lbl.pack(side="left", padx=(0, 20))

        self._wins_lbl = tk.Label(
            row2, text="Wins: 0  Losses: 0  Win Rate: --%",
            fg=GREEN_DIM, bg=BG_PANEL, font=FONT_MONO,
        )
        self._wins_lbl.pack(side="left")

    # ── [D] Position cards ────────────────────────────────────────────────

    def _build_position_cards(self, parent: tk.Frame) -> None:
        tk.Label(
            parent,
            text="━━━━━━━━━━  OPEN POSITIONS (0/3)  ━━━━━━━━━━",
            fg=GREEN_MID, bg=BG, font=("Courier", 10, "bold"),
        ).pack(pady=(6, 4))
        self._pos_section_lbl = parent.winfo_children()[-1]

        cards_row = tk.Frame(parent, bg=BG)
        cards_row.pack(fill="x", pady=(0, 6))

        self._card_frames: list[dict] = []
        for i in range(3):
            card = tk.Frame(
                cards_row, bg=BG_PANEL,
                highlightbackground=GREEN_DIM, highlightthickness=1,
                width=310, height=170,
            )
            card.pack(side="left", expand=True, fill="both", padx=(0 if i == 0 else 6, 0))
            card.pack_propagate(False)
            widgets = self._build_card(card, i)
            self._card_frames.append(widgets)

    def _build_card(self, parent: tk.Frame, slot_idx: int) -> dict:
        """Build a single position card. Returns dict of widget references."""
        w = {}

        # Header: SLOT N label + pair name
        hdr = tk.Frame(parent, bg=BG_PANEL)
        hdr.pack(fill="x", padx=8, pady=(6, 0))
        w["slot_lbl"] = tk.Label(
            hdr, text=f"SLOT {slot_idx + 1}", fg=GREEN_DIM, bg=BG_PANEL,
            font=("Courier", 8),
        )
        w["slot_lbl"].pack(side="left")
        w["pair_lbl"] = tk.Label(
            hdr, text="EMPTY", fg=GREEN_DIM, bg=BG_PANEL,
            font=("Courier", 11, "bold"),
        )
        w["pair_lbl"].pack(side="right")

        # Side badge
        w["side_lbl"] = tk.Label(
            parent, text="", fg=GREEN_DIM, bg=BG_PANEL, font=("Courier", 9),
        )
        w["side_lbl"].pack(fill="x", padx=8)

        # Price row
        pr = tk.Frame(parent, bg=BG_PANEL)
        pr.pack(fill="x", padx=8, pady=(2, 0))
        tk.Label(pr, text="Entry:", fg=GREEN_DIM, bg=BG_PANEL, font=FONT_SMALL).pack(side="left")
        w["entry_lbl"] = tk.Label(pr, text="—", fg=WHITE_DIM, bg=BG_PANEL, font=FONT_MONO)
        w["entry_lbl"].pack(side="left", padx=(4, 14))
        tk.Label(pr, text="Now:", fg=GREEN_DIM, bg=BG_PANEL, font=FONT_SMALL).pack(side="left")
        w["current_lbl"] = tk.Label(pr, text="—", fg=CYAN_HI, bg=BG_PANEL, font=FONT_MONO)
        w["current_lbl"].pack(side="left", padx=(4, 0))

        # PnL row
        pnl_r = tk.Frame(parent, bg=BG_PANEL)
        pnl_r.pack(fill="x", padx=8, pady=(2, 0))
        tk.Label(pnl_r, text="P&L:", fg=GREEN_DIM, bg=BG_PANEL, font=FONT_SMALL).pack(side="left")
        w["pnl_lbl"] = tk.Label(pnl_r, text="—", fg=GREEN_DIM, bg=BG_PANEL, font=("Courier", 10, "bold"))
        w["pnl_lbl"].pack(side="left", padx=(4, 0))

        # PnL bar
        w["bar_lbl"] = tk.Label(
            parent, text="", fg=GREEN_DIM, bg=BG_PANEL, font=("Courier", 9),
        )
        w["bar_lbl"].pack(fill="x", padx=8, pady=(1, 0))

        # SL / TP row
        sltp = tk.Frame(parent, bg=BG_PANEL)
        sltp.pack(fill="x", padx=8, pady=(1, 0))
        tk.Label(sltp, text="SL:", fg=RED_HI, bg=BG_PANEL, font=FONT_SMALL).pack(side="left")
        w["sl_lbl"] = tk.Label(sltp, text="—", fg=RED_HI, bg=BG_PANEL, font=FONT_MONO)
        w["sl_lbl"].pack(side="left", padx=(2, 12))
        tk.Label(sltp, text="TP:", fg=GREEN_MID, bg=BG_PANEL, font=FONT_SMALL).pack(side="left")
        w["tp_lbl"] = tk.Label(sltp, text="—", fg=GREEN_MID, bg=BG_PANEL, font=FONT_MONO)
        w["tp_lbl"].pack(side="left", padx=(2, 0))

        # Scanning animation label (shown when slot is empty but bot running)
        w["anim_lbl"] = tk.Label(
            parent, text="", fg=GREEN_DIM, bg=BG_PANEL, font=("Courier", 9),
        )
        w["anim_lbl"].pack(fill="x", padx=8, pady=(2, 0))

        # Force sell button
        w["sell_btn"] = tk.Button(
            parent, text="[ ✕  FORCE SELL ]",
            fg=RED_HI, bg=BG_PANEL,
            activebackground="#1a0000", activeforeground=RED_HI,
            font=("Courier", 9, "bold"), relief="flat", bd=1,
            highlightbackground="#330000", highlightthickness=1,
            padx=8, pady=3,
            command=lambda idx=slot_idx: self._force_sell_slot(idx),
            state="disabled",
        )
        w["sell_btn"].pack(pady=(4, 6))

        return w

    # ── [E] Trade history ─────────────────────────────────────────────────

    def _build_trade_history(self, parent: tk.Frame) -> None:
        tk.Label(
            parent,
            text="━━━━━━━━━━  TRADE HISTORY  ━━━━━━━━━━",
            fg=GREEN_MID, bg=BG, font=("Courier", 10, "bold"),
        ).pack(pady=(6, 4))

        hist_frame = tk.Frame(parent, bg=BG_PANEL,
                              highlightbackground=GREEN_DIM, highlightthickness=1)
        hist_frame.pack(fill="both", expand=True, pady=(0, 4))

        cols = ("TIME", "PAIR", "SIDE", "ENTRY", "EXIT", "PnL $", "PnL %", "REASON")
        self._hist_tree = ttk.Treeview(
            hist_frame, columns=cols, show="headings", height=5,
        )
        widths = [90, 110, 50, 100, 100, 80, 75, 110]
        for col, w in zip(cols, widths):
            self._hist_tree.heading(col, text=col, anchor="center")
            self._hist_tree.column(col, width=w, anchor="center", stretch=False)

        self._hist_tree.tag_configure("win", foreground=GREEN_HI)
        self._hist_tree.tag_configure("loss", foreground=RED_HI)
        self._hist_tree.tag_configure("flat", foreground=YELLOW_HI)

        hsb = ttk.Scrollbar(hist_frame, orient="horizontal", command=self._hist_tree.xview)
        vsb = ttk.Scrollbar(hist_frame, orient="vertical", command=self._hist_tree.yview)
        self._hist_tree.configure(xscrollcommand=hsb.set, yscrollcommand=vsb.set)
        self._hist_tree.pack(side="left", fill="both", expand=True)
        vsb.pack(side="right", fill="y")
        hsb.pack(side="bottom", fill="x")

    # ================================================================== #
    # BOT LIFECYCLE
    # ================================================================== #

    def start_bot(self) -> None:
        if not self.exchange.is_connected:
            messagebox.showerror("Not Connected", "Please connect to Gate.io first (AUTH tab).")
            return

        # Validate inputs
        try:
            amount = float(self._amount_entry.get())
            sl_pct = float(self._sl_entry.get())
            tp_pct = float(self._tp_entry.get())
        except ValueError:
            messagebox.showerror("Invalid Config", "Amount, SL%, and TP% must be numbers.")
            return

        if amount <= 0 or sl_pct <= 0 or tp_pct <= 0:
            messagebox.showerror("Invalid Config", "Amount, SL%, and TP% must be positive.")
            return

        min_vol = self._vol_map.get(self._minvol_var.get(), 50_000)

        self._is_running = True
        self._start_time = time.time()
        self._session_pnl = 0.0
        self._win_count = 0
        self._loss_count = 0

        # Capture market type + leverage before spawning threads
        self._market_type = self._market_var.get().lower()   # "spot" or "futures"
        try:
            self._leverage = int(self._leverage_entry.get())
        except ValueError:
            self._leverage = config.AUTO_DEFAULT_LEVERAGE

        # Capture HTF filter setting before spawning threads
        confirm_tf = "1h" if self._htf_var.get() else ""

        # Create scanner
        self._scanner = AutoScanner(
            exchange=self.exchange,
            gui_queue=self.gui_queue,
            min_volume=min_vol,
            market_type=self._market_type,
            confirm_tf=confirm_tf,
        )

        # Create engine (starts empty; configs added after scan)
        self._engine = BotEngine(
            exchange=self.exchange,
            gui_queue=self.gui_queue,
            global_max_positions=3,
            rescan_callback=self._on_rescan_trigger,
        )
        self._engine.configure([])
        self._engine.start()

        # Start live price updater thread
        self._price_stop = threading.Event()
        threading.Thread(
            target=self._price_update_loop,
            daemon=True,
            name="PriceUpdater",
        ).start()

        # Update UI
        self._start_btn.config(state="disabled")
        self._stop_btn.config(state="normal")
        self._rescan_btn.config(state="normal")
        self._bot_status_lbl.config(text="◉ SCANNING...", fg=YELLOW_HI)

        self._emit_log("[AUTO] Bot started — initial scan beginning...")

        # Run first scan in daemon thread
        threading.Thread(
            target=self._do_scan_and_deploy,
            daemon=True,
            name="InitialScan",
        ).start()

    def _price_update_loop(self) -> None:
        """Daemon thread: fetches live prices every 2s and pushes to position cards."""
        while self._is_running and not self._price_stop.is_set():
            try:
                symbols = [s for s in self._slot_symbols if s is not None]
                if symbols and self.exchange.is_connected:
                    tickers = self.exchange.fetch_tickers(symbols)
                    for sym, tick in tickers.items():
                        price = float(tick.get("last") or tick.get("close") or 0)
                        if not price:
                            continue
                        idx = self._find_slot(sym)
                        if idx < 0:
                            continue
                        slot_data = self._slot_data[idx]
                        if not slot_data:
                            continue

                        entry = float(slot_data.get("entry") or price)
                        side = slot_data.get("side", "buy")
                        sign = 1 if str(side).lower() == "buy" else -1
                        pnl_pct = sign * (price - entry) / entry * 100 if entry else 0.0
                        qty = float(slot_data.get("qty") or 0)
                        pnl_usd = sign * qty * (price - entry) if qty and entry else 0.0

                        updated = dict(slot_data)
                        updated["current"] = price
                        updated["pnl_pct"] = pnl_pct
                        updated["pnl_usd"] = pnl_usd

                        # Schedule UI update in main thread (thread-safe)
                        self.frame.after(0, lambda i=idx, d=updated: self._update_slot(i, d))
            except Exception as e:
                logger.debug(f"Price updater: {e}")

            # Update every 1 second for faster price updates
            self._price_stop.wait(timeout=1.0)

    def stop_bot(self) -> None:
        self._is_running = False
        if hasattr(self, "_price_stop"):
            self._price_stop.set()
        if self._engine:
            self._engine.stop()
            self._engine = None
        self._scanner = None

        # Clear cards
        for i in range(3):
            self._clear_slot(i)
        self._slot_symbols = [None, None, None]
        self._slot_data = [{}, {}, {}]

        self._start_btn.config(state="normal")
        self._stop_btn.config(state="disabled")
        self._rescan_btn.config(state="disabled")
        self._bot_status_lbl.config(text="■ BOT STOPPED", fg=GREEN_DIM)
        self._pos_section_lbl.config(text="━━━━━━━━━━  OPEN POSITIONS (0/3)  ━━━━━━━━━━")
        self._emit_log("[AUTO] Bot stopped.")

    def _force_rescan(self) -> None:
        if not self._is_running:
            return
        if self._scanning:
            self._emit_log("[AUTO] Scan already in progress...")
            return
        self._emit_log("[AUTO] Force rescan triggered by user")
        threading.Thread(
            target=self._do_scan_and_deploy,
            daemon=True,
            name="ForceScan",
        ).start()

    def _sync_wallet(self) -> None:
        """Fetch actual wallet holdings from API (spot + futures) and show any non-dust positions (>$2) in the cards."""
        if not self.exchange.is_connected:
            self._emit_log("[SYNC] Not connected to exchange")
            return
        self._emit_log("[SYNC] Fetching wallet holdings from Gate.io (spot + futures)...")
        self._sync_btn.config(state="disabled", text="[ ⟳  SYNCING... ]")

        def _do_sync():
            _QUOTE = {"USDT", "USDC", "BTC", "ETH", "BNB", "BUSD", "DAI", "EUR", "USD"}
            found = []

            # 1. Fetch FUTURES positions using SAME method as bot loop (CCXT)
            try:
                futures_positions = self.exchange.fetch_positions(params={"settle": "usdt"})
                for pos in futures_positions:
                    # CCXT format: contracts, entryPrice, unrealizedPnl
                    size = float(pos.get("contracts") or 0)
                    if size <= 0:
                        continue  # Skip zero-size (not real positions)
                    
                    contract = pos.get("symbol", "").replace("/", "_")
                    entry_price = float(pos.get("entryPrice") or 0)
                    unrealised_pnl = float(pos.get("unrealizedPnl") or 0)
                    leverage = pos.get("leverage", "1")
                    
                    # Fetch current price for display
                    contract_display = contract.replace("_", "/")
                    try:
                        ticker = self.exchange.fetch_ticker(contract_display)
                        current_price = float(ticker.get("last") or 0)
                    except Exception:
                        current_price = entry_price

                    notional = size * current_price
                    if notional < 2.0:
                        continue  # dust

                    # Calculate PnL % based on position value
                    position_value = size * entry_price
                    pnl_pct = (unrealised_pnl / position_value * 100) if position_value else 0.0

                    found.append({
                        "symbol": contract_display,
                        "side": "BUY" if size > 0 else "SELL",
                        "qty": size,
                        "entry": entry_price,
                        "current": current_price,
                        "pnl_usd": unrealised_pnl,
                        "pnl_pct": pnl_pct,
                        "sl_price": None,
                        "tp_price": None,
                    })
                    self._emit_log(f"[SYNC] Futures: {contract_display} size={size} entry=${entry_price:.4f} PnL=${unrealised_pnl:.2f} ({pnl_pct:.2f}%)")
            except Exception as e:
                self._emit_log(f"[SYNC] Futures fetch failed: {e}")
            
            # 2. Fetch SPOT holdings
            try:
                balance = self.exchange.fetch_balance()
                for currency, info in balance.items():
                    if currency in _QUOTE:
                        continue
                    total = float(info.get("total") or info.get("free") or 0)
                    if total <= 0:
                        continue
                    symbol = f"{currency}/USDT"
                    
                    # Skip if already found in futures
                    if any(f["symbol"] == symbol for f in found):
                        continue
                    
                    try:
                        ticker = self.exchange.fetch_ticker(symbol)
                        price = float(ticker.get("last") or 0)
                        if not price:
                            continue
                        notional = total * price
                        if notional < 2.0:
                            continue  # dust
                        # Try to get real avg cost
                        entry = price
                        pnl_usd = total * (price - entry)
                        pnl_pct = 0.0
                        try:
                            cost_info = self.exchange.get_average_cost(symbol)
                            if cost_info.get("average_cost"):
                                entry = cost_info["average_cost"]
                                pnl_usd = total * (price - entry)
                                pnl_pct = (price - entry) / entry * 100 if entry else 0.0
                        except Exception:
                            pass
                        found.append({
                            "symbol": symbol,
                            "side": "BUY",
                            "qty": total,
                            "entry": entry,
                            "current": price,
                            "pnl_usd": pnl_usd,
                            "pnl_pct": pnl_pct,
                            "sl_price": None,
                            "tp_price": None,
                        })
                        self._emit_log(f"[SYNC] Spot: {symbol} qty={total} entry=${entry:.4f} PnL=${pnl_usd:.2f}")
                    except Exception:
                        continue
            except Exception as e:
                self._emit_log(f"[SYNC] Spot fetch failed: {e}")

            def _update():
                # Clear all slots first, then repopulate from wallet
                for i in range(3):
                    self._clear_slot(i)
                self._slot_symbols = [None, None, None]
                for pos_data in found[:3]:
                    self.on_position_update(pos_data)
                n = len(found)
                self._emit_log(f"[SYNC] Found {n} holding(s) above $2")
                self._sync_btn.config(state="normal", text="[ ⟳  SYNC WALLET ]")

            self.frame.after(0, _update)

        threading.Thread(target=_do_sync, daemon=True, name="SyncWallet").start()

    def _on_rescan_trigger(self) -> None:
        """Called by engine in daemon thread when a position closes."""
        if not self._is_running:
            return
        open_count = len(self._engine.get_positions()) if self._engine else 0
        self._emit_log(f"[AUTO] Position closed — {open_count}/3 open — rescanning for replacement...")
        self._do_scan_and_deploy()

    def _do_scan_and_deploy(self) -> None:
        """
        Run a full scan then deploy new BotConfigs for top pairs.
        Runs in a daemon thread.
        """
        with self._scan_lock:
            if self._scanning:
                return
            self._scanning = True

        try:
            if not self._is_running or not self._scanner:
                return

            # Exclude already-held symbols
            current_positions = set()
            if self._engine:
                current_positions = set(self._engine.get_positions().keys())

            self.frame.after(0, lambda: self._bot_status_lbl.config(
                text="◉ SCANNING...", fg=YELLOW_HI
            ))

            result = self._scanner.scan(exclude_symbols=current_positions)
            self._last_scan = result

            if not result.selected:
                self._emit_log("[AUTO] No qualifying pairs found — will retry on next trigger")
                self.frame.after(0, lambda: self._bot_status_lbl.config(
                    text="▶ RUNNING — no signal", fg=GREEN_MID
                ))
                return

            # Build BotConfigs for selected pairs
            try:
                amount = float(self._amount_entry.get())
                sl_pct = float(self._sl_entry.get())
                tp_pct = float(self._tp_entry.get())
            except ValueError:
                amount, sl_pct, tp_pct = (
                    config.AUTO_DEFAULT_AMOUNT_USD,
                    config.AUTO_DEFAULT_SL_PCT,
                    config.AUTO_DEFAULT_TP_PCT,
                )

            market_type = getattr(self, "_market_type", "spot")
            leverage    = getattr(self, "_leverage", 1)

            new_configs = []
            for ps in result.selected:
                cfg = BotConfig(
                    symbol=ps.symbol,
                    strategy_name=_best_strategy(),
                    timeframe=config.SCANNER_TIMEFRAME,
                    dry_run=False,
                    position_size_usd=amount,
                    use_fixed_usd=True,
                    stop_loss_pct=sl_pct,
                    take_profit_pct=tp_pct,
                    trailing_stop=True,
                    trailing_pct=config.AUTO_DEFAULT_TRAILING_PCT,
                    use_atr_stop=False,
                    max_trades=1,
                    min_confidence=config.SCANNER_MIN_CONFIDENCE,
                    product_type=market_type,
                    use_leverage=(market_type == "futures"),
                    leverage=leverage if market_type == "futures" else 1,
                    margin_mode=config.AUTO_DEFAULT_MARGIN_MODE,
                    interval=10,
                )
                new_configs.append(cfg)

            if self._engine:
                self._engine.update_configs(new_configs)

            sel_str = ", ".join(ps.symbol for ps in result.selected)
            self._emit_log(f"[AUTO] Deployed configs: {sel_str}")
            self.frame.after(0, lambda: self._bot_status_lbl.config(
                text=f"▶ AUTO BOT RUNNING", fg=GREEN_HI
            ))

        finally:
            with self._scan_lock:
                self._scanning = False

    # ================================================================== #
    # SLOT MANAGEMENT
    # ================================================================== #

    def _assign_slot(self, symbol: str) -> int:
        """Assign symbol to first free slot. Returns slot index or -1."""
        for i, s in enumerate(self._slot_symbols):
            if s is None:
                self._slot_symbols[i] = symbol
                return i
        return -1

    def _find_slot(self, symbol: str) -> int:
        """Find slot index for symbol, or -1."""
        try:
            return self._slot_symbols.index(symbol)
        except ValueError:
            return -1

    def _clear_slot(self, idx: int) -> None:
        """Reset a slot to empty state."""
        self._slot_symbols[idx] = None
        self._slot_data[idx] = {}
        w = self._card_frames[idx]
        w["pair_lbl"].config(text="EMPTY", fg=GREEN_DIM)
        w["side_lbl"].config(text="")
        w["entry_lbl"].config(text="—", fg=WHITE_DIM)
        w["current_lbl"].config(text="—", fg=CYAN_HI)
        w["pnl_lbl"].config(text="—", fg=GREEN_DIM)
        w["bar_lbl"].config(text="")
        w["sl_lbl"].config(text="—")
        w["tp_lbl"].config(text="—")
        w["sell_btn"].config(state="disabled")
        # Border back to dim
        w["pair_lbl"].master.master.config(highlightbackground=GREEN_DIM)

    def _update_slot(self, idx: int, data: dict) -> None:
        """Update card display for slot idx from position data dict."""
        self._slot_data[idx] = data
        w = self._card_frames[idx]

        symbol = data.get("symbol", "")
        side = data.get("side", "buy").upper()
        entry = data.get("entry", 0.0)
        current = data.get("current", entry)
        pnl_usd = data.get("pnl_usd", 0.0)
        pnl_pct = data.get("pnl_pct", 0.0)
        sl_price = data.get("sl_price")
        tp_price = data.get("tp_price")

        pnl_color = GREEN_HI if pnl_usd >= 0 else RED_HI
        pnl_sign = "+" if pnl_usd >= 0 else ""

        w["pair_lbl"].config(text=symbol, fg=GREEN_HI)
        w["side_lbl"].config(
            text=f"{'▲' if side == 'BUY' else '▼'} {side}",
            fg=GREEN_HI if side == "BUY" else RED_HI,
        )
        fp = self._fmt_price
        w["entry_lbl"].config(text=fp(entry), fg=WHITE_DIM)
        w["current_lbl"].config(text=fp(current), fg=CYAN_HI)
        w["pnl_lbl"].config(
            text=f"{pnl_sign}${pnl_usd:,.2f}  ({pnl_sign}{pnl_pct:.2f}%)",
            fg=pnl_color,
        )

        # PnL bar
        bar_str, bar_color = self._pnl_bar(pnl_pct, data.get("sl_pct", 2.0), data.get("tp_pct", 3.0))
        w["bar_lbl"].config(text=bar_str, fg=bar_color)

        if sl_price is not None:
            w["sl_lbl"].config(text=fp(sl_price))
        if tp_price is not None:
            w["tp_lbl"].config(text=fp(tp_price))

        w["sell_btn"].config(state="normal")
        w["anim_lbl"].config(text="")

        # Border color: green if profit, red if loss
        border_col = GREEN_MID if pnl_usd >= 0 else "#550000"
        w["pair_lbl"].master.master.config(highlightbackground=border_col)

    def _force_sell_slot(self, idx: int) -> None:
        symbol = self._slot_symbols[idx]
        if not symbol or not self._engine:
            return

        data = self._slot_data[idx]
        pnl = data.get("pnl_usd", 0.0)
        pnl_str = f"+${pnl:.2f}" if pnl >= 0 else f"-${abs(pnl):.2f}"

        if not messagebox.askyesno(
            "Force Sell",
            f"Close {symbol} at market price?\nCurrent PnL: {pnl_str}",
        ):
            return

        w = self._card_frames[idx]
        w["sell_btn"].config(text="[ ⏳ CLOSING... ]", state="disabled")

        def _do_close():
            try:
                self._engine.force_close(symbol)
            except Exception as e:
                self._emit_log(f"[ERROR] Force close failed: {e}")
            finally:
                self.frame.after(0, lambda: w["sell_btn"].config(text="[ ✕  FORCE SELL ]"))

        threading.Thread(target=_do_close, daemon=True, name="ForceClose").start()

    @staticmethod
    def _fmt_price(p: float) -> str:
        """Format price with appropriate decimal places based on magnitude."""
        if not p:
            return "$0"
        if p >= 100:
            return f"${p:.2f}"
        if p >= 1:
            return f"${p:.4f}"
        if p >= 0.01:
            return f"${p:.6f}"
        return f"${p:.8f}"

    def _pnl_bar(self, pnl_pct: float, sl_pct: float, tp_pct: float, width: int = 18) -> tuple:
        """Render a unicode block progress bar between SL and TP."""
        total_range = sl_pct + tp_pct
        if total_range <= 0:
            return "SL ┤" + "░" * width + "├ TP", GREEN_DIM
        # Position on bar: 0 = at SL, width = at TP
        pos = (pnl_pct + sl_pct) / total_range
        pos = max(0.0, min(1.0, pos))
        filled = round(pos * width)
        bar = "█" * filled + "░" * (width - filled)
        color = GREEN_HI if pnl_pct >= 0 else RED_HI
        return f"SL ┤{bar}├ TP", color

    # ================================================================== #
    # QUEUE HANDLERS (called from main thread via app.py _dispatch)
    # ================================================================== #

    def on_position_update(self, data: dict) -> None:
        symbol = data.get("symbol")
        if not symbol:
            return

        if data.get("closed"):
            idx = self._find_slot(symbol)
            if idx >= 0:
                self._clear_slot(idx)
            self._refresh_pos_header()
            return

        # Assign to slot if new
        idx = self._find_slot(symbol)
        if idx < 0:
            idx = self._assign_slot(symbol)
        if idx < 0:
            return  # all slots full, shouldn't happen

        # Compute sl/tp % for bar
        entry = data.get("entry", 0.0) or 1.0
        sl = data.get("sl_price")
        tp = data.get("tp_price")
        sl_pct = abs((sl - entry) / entry * 100) if sl and entry else 2.0
        tp_pct = abs((tp - entry) / entry * 100) if tp and entry else 3.0
        data["sl_pct"] = sl_pct
        data["tp_pct"] = tp_pct

        self._update_slot(idx, data)
        self._refresh_pos_header()

    def on_ticker_update(self, data: dict) -> None:
        symbol = data.get("symbol")
        price = data.get("last") or data.get("price")
        if not symbol or not price:
            return

        idx = self._find_slot(symbol)
        if idx < 0:
            return

        slot_data = self._slot_data[idx]
        if not slot_data:
            return

        price = float(price)
        entry = slot_data.get("entry", price) or price
        side = slot_data.get("side", "buy")
        sign = 1 if str(side).lower() == "buy" else -1
        pnl_pct = sign * (price - entry) / entry * 100 if entry else 0.0
        qty = slot_data.get("qty", 0.0)
        pnl_usd = sign * qty * (price - entry) if qty and entry else 0.0

        updated = dict(slot_data)
        updated["current"] = price
        updated["pnl_pct"] = pnl_pct
        updated["pnl_usd"] = pnl_usd
        self._update_slot(idx, updated)

    def on_market_update(self, data: dict) -> None:  # noqa: ARG002
        # No-op — automated bot doesn't use market signals from market tab
        _ = data

    def on_bot_trade(self, data: dict) -> None:
        t_type = data.get("type", "")
        if t_type == "exit":
            pnl = data.get("pnl_usd", 0.0)
            self._session_pnl += pnl
            if pnl > 0:
                self._win_count += 1
            else:
                self._loss_count += 1
            self._add_history_row(data)

    def on_scan_update(self, data: dict) -> None:
        phase = data.get("phase", "")
        scanned = data.get("scanned", 0)
        total = data.get("total", 0)
        pct = int(data.get("progress", 0) * 100)
        current_sym = data.get("current_symbol", "")

        if phase == "starting":
            # Clear treeview and reset live state
            for row in self._scan_tree.get_children():
                self._scan_tree.delete(row)
            self._scan_live_rows = {}
            self._scan_live_count = 0
            self._scan_phase_lbl.config(text="◉ SCANNING", fg=YELLOW_HI)
            self._scan_progress["value"] = 0
            self._scan_count_lbl.config(text="0 / ?", fg=YELLOW_HI)
            self._scan_current_lbl.config(text="")
            self._scan_status_lbl.config(text="Scan starting...", fg=YELLOW_HI)

        elif phase == "scanning":
            # Update progress bar + current symbol label
            self._scan_progress["value"] = pct
            self._scan_count_lbl.config(text=f"{scanned} / {total}", fg=YELLOW_HI)
            if current_sym:
                self._scan_current_lbl.config(
                    text=f"→ {current_sym}", fg=YELLOW_HI
                )
            self._scan_status_lbl.config(
                text=f"Scanning {scanned}/{total} pairs...  Hold tight.",
                fg=YELLOW_HI,
            )

        elif phase == "pair_scored":
            # Live-insert the scored pair into the treeview
            ps = data.get("scored_pair")
            self._scan_progress["value"] = pct
            self._scan_count_lbl.config(text=f"{scanned} / {total}", fg=YELLOW_HI)
            if current_sym:
                self._scan_current_lbl.config(text=f"→ {current_sym}", fg=YELLOW_HI)
            if ps is not None:
                self._scan_live_count += 1
                votes_str = f"{ps.buy_votes}/{ps.total_strategies}"
                vol_str = _fmt_volume(ps.volume_24h)
                adx_str = f"{ps.adx:.0f}" if ps.adx else "-"
                htf_str = "YES" if ps.htf_confirmed else "NO"
                
                # Format vote details compactly for live update
                vote_str_parts = []
                for vd in ps.vote_details[:4]:
                    parts = vd.split("=")
                    if len(parts) >= 2:
                        strat_name = parts[0]
                        rest = parts[1]
                        if "✓BUY" in rest:
                            signal = "✓"
                            reason = rest.split("[")[-1].rstrip("]") if "[" in rest else ""
                        elif "✗SELL" in rest:
                            signal = "✗"
                            reason = rest.split("[")[-1].rstrip("]") if "[" in rest else ""
                        else:
                            signal = "—"
                            reason = rest.split("[")[-1].rstrip("]") if "[" in rest else ""
                        vote_str_parts.append(f"{strat_name[:6]}:{signal}{reason[:10]}")
                strategies_str = "  ".join(vote_str_parts) if vote_str_parts else "scanning..."
                
                # Determine status/tag for live update
                if ps.skip_reason:
                    tag = "rejected"
                    status = f"REJECTED: {ps.skip_reason}"
                elif ps.buy_votes >= 2:
                    tag = "scanning"
                    status = "SIGNAL ▲"
                else:
                    tag = "scanning"
                    status = "wait"
                
                iid = self._scan_tree.insert(
                    "", "end",
                    values=(
                        self._scan_live_count,
                        ps.symbol,
                        f"{ps.composite_score:.2f}",
                        votes_str,
                        f"{ps.avg_confidence * 100:.0f}%",
                        adx_str,
                        htf_str,
                        vol_str,
                        strategies_str,
                        status,
                    ),
                    tags=(tag,),
                )
                self._scan_live_rows[ps.symbol] = iid
                # Auto-scroll to show latest
                self._scan_tree.see(iid)

        elif phase == "complete":
            result: ScanResult = data.get("result")
            if result:
                self._refresh_scan_treeview(result)
            self._scan_phase_lbl.config(text="✓ COMPLETE", fg=GREEN_HI)
            self._scan_progress["value"] = 100
            self._scan_count_lbl.config(text=f"{total} / {total}", fg=GREEN_MID)
            self._scan_current_lbl.config(text="")

        elif phase == "trigger":
            reason = data.get("reason", "")
            open_count = data.get("open_count", 0)
            self._scan_phase_lbl.config(text="◉ RESCAN", fg=YELLOW_HI)
            self._scan_progress["value"] = 0
            for row in self._scan_tree.get_children():
                self._scan_tree.delete(row)
            self._scan_live_rows = {}
            self._scan_live_count = 0
            self._scan_status_lbl.config(
                text=f"Rescanning — {open_count}/3 open — reason: {reason}",
                fg=YELLOW_HI,
            )

    # ================================================================== #
    # HELPERS
    # ================================================================== #

    def _refresh_scan_treeview(self, result: ScanResult) -> None:
        # Clear whatever was live-inserted and rebuild sorted final view
        for row in self._scan_tree.get_children():
            self._scan_tree.delete(row)
        self._scan_live_rows = {}
        self._scan_live_count = 0

        selected_symbols = {ps.symbol for ps in result.selected}

        # Show all candidates (up to 30 for readability)
        for i, ps in enumerate(result.candidates[:30]):
            if ps.symbol in selected_symbols:
                tag = "selected"
                status = "TRADING ✓"
            elif ps.skip_reason:
                tag = "rejected"
                status = f"REJECTED: {ps.skip_reason}"
            else:
                tag = "available"
                status = "standby"
            
            votes_str = f"{ps.buy_votes}/{ps.total_strategies}"
            vol_str = _fmt_volume(ps.volume_24h)
            adx_str = f"{ps.adx:.0f}" if ps.adx else "-"
            htf_str = "YES" if ps.htf_confirmed else "NO"
            
            # Format vote details compactly: "Supertrend=✓BUY[bullish] | Hull=✗SELL[bearish] | ..."
            # Only show first 4 strategies to fit in column
            vote_str_parts = []
            for vd in ps.vote_details[:4]:
                # Compact format: remove confidence %, keep only strategy name and reason
                parts = vd.split("=")
                if len(parts) >= 2:
                    strat_name = parts[0]
                    rest = parts[1]
                    # Extract signal type and reason
                    if "✓BUY" in rest:
                        signal = "✓"
                        reason = rest.split("[")[-1].rstrip("]") if "[" in rest else ""
                    elif "✗SELL" in rest:
                        signal = "✗"
                        reason = rest.split("[")[-1].rstrip("]") if "[" in rest else ""
                    else:
                        signal = "—"
                        reason = rest.split("[")[-1].rstrip("]") if "[" in rest else ""
                    vote_str_parts.append(f"{strat_name[:6]}:{signal}{reason[:10]}")
            
            strategies_str = "  ".join(vote_str_parts) if vote_str_parts else "no data"
            if len(ps.vote_details) > 4:
                strategies_str += f" ...(+{len(ps.vote_details) - 4})"
            
            self._scan_tree.insert(
                "", "end",
                values=(
                    i + 1,
                    ps.symbol,
                    f"{ps.composite_score:.2f}",
                    votes_str,
                    f"{ps.avg_confidence * 100:.0f}%",
                    adx_str,
                    htf_str,
                    vol_str,
                    strategies_str,
                    status,
                ),
                tags=(tag,),
            )

        ts = time.strftime("%H:%M:%S", time.localtime(result.timestamp))
        self._scan_status_lbl.config(
            text=(
                f"Last scan: {ts}  |  "
                f"{result.total_scanned} checked  |  "
                f"{len(result.candidates)} signals found  |  "
                f"top {len(result.selected)} queued (3 open max)  |  "
                f"{result.scan_duration_sec:.1f}s"
            ),
            fg=GREEN_MID,
        )

    def _refresh_pos_header(self) -> None:
        count = sum(1 for s in self._slot_symbols if s is not None)
        self._pos_section_lbl.config(
            text=f"━━━━━━━━━━  OPEN POSITIONS ({count}/3)  ━━━━━━━━━━"
        )
        self._pos_count_lbl.config(text=f"Positions: {count}/3")

    def _add_history_row(self, data: dict) -> None:
        pnl = data.get("pnl_usd", 0.0)
        tag = "win" if pnl > 0 else ("loss" if pnl < 0 else "flat")
        sign = "+" if pnl >= 0 else ""
        ts = time.strftime("%H:%M:%S")
        row = (
            ts,
            data.get("symbol", ""),
            data.get("side", "").upper(),
            f"${data.get('entry', 0):.12f}",
            f"${data.get('exit', 0):.12f}",
            f"{sign}${pnl:.12f}",
            f"{sign}{data.get('pnl_pct', 0):.12f}%",
            data.get("reason", ""),
        )
        self._hist_tree.insert("", 0, values=row, tags=(tag,))
        self._trade_history.insert(0, data)
        # Keep last 50
        if len(self._trade_history) > 50:
            self._trade_history = self._trade_history[:50]
        children = self._hist_tree.get_children()
        if len(children) > 50:
            self._hist_tree.delete(children[-1])

    def _emit_log(self, msg: str) -> None:
        try:
            self.gui_queue.put_nowait({"type": "log", "data": msg})
        except queue.Full:
            pass

    # ================================================================== #
    # TIMERS
    # ================================================================== #

    def _start_clock(self) -> None:
        self._tick_status()

    def _tick_status(self) -> None:
        try:
            if self._is_running and self._start_time:
                elapsed = int(time.time() - self._start_time)
                h, rem = divmod(elapsed, 3600)
                m, s = divmod(rem, 60)
                self._uptime_lbl.config(text=f"Uptime: {h:02d}:{m:02d}:{s:02d}", fg=GREEN_MID)

                pnl_color = GREEN_HI if self._session_pnl >= 0 else RED_HI
                sign = "+" if self._session_pnl >= 0 else ""
                self._pnl_lbl.config(
                    text=f"Session PnL: {sign}${self._session_pnl:.12f}", fg=pnl_color
                )

                total = self._win_count + self._loss_count
                wr = f"{self._win_count / total * 100:.0f}%" if total > 0 else "--%"
                self._wins_lbl.config(
                    text=f"Wins: {self._win_count}  Losses: {self._loss_count}  Win Rate: {wr}",
                    fg=GREEN_MID,
                )
        except Exception:
            pass

        self.frame.after(1000, self._tick_status)

    def _start_scan_anim(self) -> None:
        self._tick_scan_anim()

    def _tick_scan_anim(self) -> None:
        global _SCAN_ANIM_IDX
        try:
            if self._is_running:
                frame = _SCAN_ANIM[_SCAN_ANIM_IDX % len(_SCAN_ANIM)]
                _SCAN_ANIM_IDX += 1
                for i, sym in enumerate(self._slot_symbols):
                    if sym is None:
                        self._card_frames[i]["anim_lbl"].config(
                            text=f"  {frame}  awaiting signal...", fg=GREEN_DIM
                        )
                    else:
                        self._card_frames[i]["anim_lbl"].config(text="")
        except Exception:
            pass

        self.frame.after(200, self._tick_scan_anim)


# ================================================================== #
# HELPERS
# ================================================================== #

def _best_strategy() -> str:
    """Return the highest-priority scanner strategy name."""
    priority = ["Supertrend", "EMA Ribbon", "MACD", "RSI Oscillator", "Hull MA"]
    for name in priority:
        if name in config.SCANNER_STRATEGIES:
            return name
    return config.SCANNER_STRATEGIES[0] if config.SCANNER_STRATEGIES else "Supertrend"


def _fmt_volume(vol: float) -> str:
    if vol >= 1_000_000:
        return f"${vol / 1_000_000:.1f}M"
    elif vol >= 1_000:
        return f"${vol / 1_000:.0f}k"
    return f"${vol:.0f}"
