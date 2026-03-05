"""
gatebot/ui/app.py
TradingApp — retro CRT terminal style main window.
4 tabs: AUTH · MARKET · BOT · LOG
"""

import queue
import random
import threading
import logging
import logging.handlers
from datetime import datetime
import tkinter as tk
from tkinter import ttk

from gatebot.exchange.wrapper import ExchangeWrapper
from gatebot.ui.style import apply_style, BG, GREEN_HI, GREEN_MID, GREEN_DIM, RED_HI, YELLOW_HI, FONT_MONO, FONT_SMALL
from gatebot.config import APP_NAME, APP_VERSION, REFRESH_INTERVAL
from gatebot.state import app_state

# ── Matrix rain constants ────────────────────────────────────────────────────
_MATRIX_CHARS = (
    "アイウエオカキクケコサシスセソタチツテトナニヌネノ"
    "ハヒフヘホマミムメモヤユヨラリルレロワヲン"
    "0123456789ABCDEF#@!$<>/\\|{}[]"
)
_TRAIL = ["#00ff41", "#00cc33", "#009922", "#006611", "#003808", "#001d04"]

logger = logging.getLogger("gatebot.app")

BANNER = (
    " ██████╗  █████╗ ████████╗███████╗   ██╗ ██████╗ \n"
    "██╔════╝ ██╔══██╗╚══██╔══╝██╔════╝   ██║██╔═══██╗\n"
    "██║  ███╗███████║   ██║   █████╗     ██║██║   ██║\n"
    "██║   ██║██╔══██║   ██║   ██╔══╝     ██║██║   ██║\n"
    "╚██████╔╝██║  ██║   ██║   ███████╗   ██║╚██████╔╝\n"
    " ╚═════╝ ╚═╝  ╚═╝   ╚═╝   ╚══════╝   ╚═╝ ╚═════╝ "
)


class TradingApp:
    """
    Main application window — retro phosphor-green CRT terminal style.
    """

    def __init__(self) -> None:
        self.root = tk.Tk()
        self.root.title(f"{APP_NAME} v{APP_VERSION}")
        self.root.geometry("1440x900")
        self.root.minsize(1200, 750)

        # Shared state
        self.exchange = ExchangeWrapper()
        self.gui_queue: queue.Queue = queue.Queue(maxsize=500)

        # Apply retro theme
        apply_style(self.root)

        # Setup logging
        self._setup_logging()

        # Build UI
        self._build_header()
        self._build_tabs()
        self._build_statusbar()

        # Start queue processor
        self.root.after(100, self._process_queue)

        # Wire close
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)

    # ------------------------------------------------------------------ #
    # UI CONSTRUCTION
    # ------------------------------------------------------------------ #

    def _build_header(self) -> None:
        """Matrix rain header banner."""
        self._hdr_canvas = tk.Canvas(
            self.root, bg=BG, height=58, highlightthickness=0
        )
        self._hdr_canvas.pack(fill="x", side="top")
        self._hdr_canvas.bind("<Configure>", self._on_header_resize)

        # Separator
        tk.Frame(self.root, bg=GREEN_DIM, height=1).pack(fill="x", side="top")

        # Matrix rain state
        self._matrix_cols  = 110
        self._matrix_drops = [random.randint(-6, 0) for _ in range(self._matrix_cols)]
        self._matrix_w     = 1300
        self._matrix_h     = 58
        self._animate_matrix()

    def _on_header_resize(self, event: tk.Event) -> None:
        self._matrix_w   = event.width
        self._matrix_cols = max(1, event.width // 12)
        if len(self._matrix_drops) != self._matrix_cols:
            self._matrix_drops = [random.randint(-6, 0)
                                   for _ in range(self._matrix_cols)]

    def _animate_matrix(self) -> None:
        c = self._hdr_canvas
        c.delete("all")

        col_w  = self._matrix_w / max(1, self._matrix_cols)
        row_h  = 10
        n_rows = self._matrix_h // row_h + 2

        for i, drop in enumerate(self._matrix_drops):
            x = int(i * col_w + col_w / 2)
            for t, color in enumerate(_TRAIL):
                row = drop - t
                y   = row * row_h
                if 0 <= y < self._matrix_h:
                    ch = random.choice(_MATRIX_CHARS)
                    fnt = ("Courier", 8, "bold") if t == 0 else ("Courier", 7)
                    c.create_text(x, y, text=ch, fill=color, font=fnt)
            self._matrix_drops[i] = drop + 1
            if drop * row_h > self._matrix_h and random.random() > 0.96:
                self._matrix_drops[i] = random.randint(-4, 0)

        # Title overlay — centred
        mid_x = self._matrix_w // 2
        mid_y = self._matrix_h // 2
        # Shadow / glow pass
        for dx, dy in [(-1, -1), (1, -1), (-1, 1), (1, 1)]:
            c.create_text(mid_x + dx, mid_y + dy,
                          text=f"◈  {APP_NAME}  v{APP_VERSION}  ◈",
                          fill="#003300", font=("Courier", 14, "bold"))
        # Main title
        c.create_text(mid_x, mid_y,
                      text=f"◈  {APP_NAME}  v{APP_VERSION}  ◈",
                      fill=GREEN_HI, font=("Courier", 14, "bold"))

        self.root.after(65, self._animate_matrix)

    def _build_tabs(self) -> None:
        """Build the 4-tab notebook."""
        self.notebook = ttk.Notebook(self.root)
        self.notebook.pack(fill="both", expand=True, padx=0, pady=0)

        # Lazy import tabs here to keep module clean
        from gatebot.ui.tabs.auth import AuthTab
        from gatebot.ui.tabs.market import MarketTab
        from gatebot.ui.tabs.bot import BotTab
        from gatebot.ui.tabs.log import LogTab

        self.auth_tab   = AuthTab(self.notebook, self.exchange, self.gui_queue)
        self.market_tab = MarketTab(self.notebook, self.exchange, self.gui_queue, app_state)
        self.bot_tab    = BotTab(self.notebook, self.exchange, self.gui_queue, app_state)
        self.log_tab    = LogTab(self.notebook, self.gui_queue)

        self.notebook.add(self.auth_tab.frame,   text="  ◈  AUTH  ")
        self.notebook.add(self.market_tab.frame, text="  ◈  MARKET  ")
        self.notebook.add(self.bot_tab.frame,    text="  ◈  BOT  ")
        self.notebook.add(self.log_tab.frame,    text="  ◈  LOG  ")

    def _build_statusbar(self) -> None:
        """Retro status bar at bottom."""
        tk.Frame(self.root, bg=GREEN_DIM, height=1).pack(fill="x", side="bottom")

        bar = tk.Frame(self.root, bg="#050f05", height=26)
        bar.pack(fill="x", side="bottom")
        bar.pack_propagate(False)

        def _sep():
            tk.Label(bar, text=" ┃ ", fg=GREEN_DIM, bg="#050f05", font=FONT_SMALL).pack(side="left")

        # Connection
        self._status_conn = tk.Label(
            bar, text="◉ DISCONNECTED", fg=RED_HI, bg="#050f05",
            font=("Courier", 9, "bold"), anchor="w"
        )
        self._status_conn.pack(side="left", padx=(10, 0))
        _sep()

        # Bot status
        self._status_bot = tk.Label(
            bar, text="BOT: IDLE", fg=GREEN_DIM, bg="#050f05",
            font=("Courier", 9, "bold"), anchor="w"
        )
        self._status_bot.pack(side="left")
        _sep()

        # Latency/data feed indicator
        self._status_feed = tk.Label(
            bar, text="FEED: ░░░░░", fg=GREEN_DIM, bg="#050f05",
            font=("Courier", 9), anchor="w"
        )
        self._status_feed.pack(side="left")

        # App name + clock — right side
        self._clock_lbl = tk.Label(
            bar, text="", fg=GREEN_MID, bg="#050f05",
            font=("Courier", 9, "bold"), anchor="e"
        )
        self._clock_lbl.pack(side="right", padx=12)
        tk.Label(bar, text=f"[{APP_NAME} v{APP_VERSION}]",
                 fg=GREEN_DIM, bg="#050f05", font=("Courier", 9)).pack(side="right", padx=4)
        self._tick_clock()
        self._tick_feed()

    def _tick_clock(self) -> None:
        now = datetime.now().strftime("%Y-%m-%d  %H:%M:%S")
        self._clock_lbl.config(text=now)
        self.root.after(1000, self._tick_clock)

    _feed_frames = ["█░░░░", "██░░░", "███░░", "████░", "█████",
                    "████░", "███░░", "██░░░", "█░░░░", "░░░░░"]
    _feed_idx = 0

    def _tick_feed(self) -> None:
        frame = self._feed_frames[self._feed_idx % len(self._feed_frames)]
        self._status_feed.config(text=f"FEED: {frame}")
        self._feed_idx += 1
        self.root.after(220, self._tick_feed)

    # ------------------------------------------------------------------ #
    # QUEUE DISPATCHER
    # ------------------------------------------------------------------ #

    def _process_queue(self) -> None:
        """Process GUI messages from background threads."""
        try:
            for _ in range(20):  # batch max 20 per tick
                msg = self.gui_queue.get_nowait()
                self._dispatch(msg)
        except queue.Empty:
            pass
        finally:
            self.root.after(100, self._process_queue)

    def _dispatch(self, msg: dict) -> None:
        kind = msg.get("type")
        data = msg.get("data", {})

        if kind == "auth_result":
            ok = data.get("ok", False)
            text = data.get("text", "")
            if ok:
                pairs = data.get("pairs", 0)
                mode = data.get("mode", "")
                self._status_conn.config(
                    text=f"◉ CONNECTED — {mode} — {pairs} pairs",
                    fg=GREEN_HI
                )
            else:
                self._status_conn.config(
                    text=f"◉ DISCONNECTED — {text}",
                    fg=RED_HI
                )
            self.auth_tab.on_auth_result(data)

        elif kind == "log":
            self.log_tab.append(str(data))

        elif kind == "ticker_update":
            self.market_tab.on_ticker_update(data)
            self.bot_tab.on_ticker_update(data)

        elif kind == "market_update":
            self.market_tab.on_market_update(data)
            self.bot_tab.on_market_update(data)

        elif kind == "bot_status":
            status = data.get("status", "")
            if status == "running":
                self._status_bot.config(text="BOT: ▶ RUNNING", fg=GREEN_HI)
            elif status == "stopped":
                self._status_bot.config(text="BOT: ■ STOPPED", fg=GREEN_MID)

        elif kind == "position_update":
            self.bot_tab.on_position_update(data)

        elif kind == "bot_trade":
            # Log the trade
            trade = data
            t_type = trade.get("type", "")
            sym = trade.get("symbol", "")
            if t_type == "entry":
                side = trade.get("side", "").upper()
                price = trade.get("price", 0)
                notional = trade.get("notional", 0)
                dry = "[DRY] " if trade.get("dry") else ""
                self.log_tab.append(
                    f"{dry}ENTER {side} {sym} @ ${price:.4f}  notional=${notional:.2f}"
                )
            elif t_type == "exit":
                pnl = trade.get("pnl_usd", 0)
                reason = trade.get("reason", "")
                sign = "+" if pnl >= 0 else ""
                dry = "[DRY] " if trade.get("dry") else ""
                self.log_tab.append(
                    f"{dry}EXIT {sym} [{reason}]  PnL={sign}${pnl:.2f}"
                )

        elif kind == "disconnect":
            self._status_conn.config(text="◉ DISCONNECTED", fg=RED_HI)
            self._status_bot.config(text="BOT: IDLE", fg=GREEN_DIM)

    # Market tab manages its own refresh loops via after() — no loop needed here.

    # ------------------------------------------------------------------ #
    # LOGGING SETUP
    # ------------------------------------------------------------------ #

    def _setup_logging(self) -> None:
        root_logger = logging.getLogger("gatebot")
        root_logger.setLevel(logging.DEBUG)

        # Queue handler → sends logs to log tab
        queue_handler = _QueueLogHandler(self.gui_queue)
        queue_handler.setLevel(logging.INFO)
        root_logger.addHandler(queue_handler)

        # File handler
        try:
            fh = logging.handlers.RotatingFileHandler(
                "trades.log", maxBytes=5 * 1024 * 1024, backupCount=3
            )
            fh.setFormatter(logging.Formatter("%(asctime)s [%(levelname)s] %(name)s: %(message)s"))
            fh.setLevel(logging.DEBUG)
            root_logger.addHandler(fh)
        except Exception:
            pass

    # ------------------------------------------------------------------ #
    # CLOSE
    # ------------------------------------------------------------------ #

    def _on_close(self) -> None:
        try:
            self.bot_tab.stop_bot()
        except Exception:
            pass
        try:
            self.market_tab._stop_websocket()
        except Exception:
            pass
        self.root.destroy()


# ── Log handler that pushes to GUI queue ──────────────────────────────────────

class _QueueLogHandler(logging.Handler):
    def __init__(self, q: queue.Queue) -> None:
        super().__init__()
        self._q = q

    def emit(self, record: logging.LogRecord) -> None:
        try:
            msg = self.format(record)
            self._q.put_nowait({"type": "log", "data": msg})
        except Exception:
            pass
