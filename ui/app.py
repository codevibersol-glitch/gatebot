"""
gatebot/ui/app.py
TradingApp — retro CRT terminal style main window.
4 tabs: AUTH · BOT · STATS · LOG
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
from gatebot.ui.style import apply_style, BG, BG_PANEL, GREEN_HI, GREEN_MID, GREEN_DIM, RED_HI, YELLOW_HI, CYAN_HI, FONT_MONO, FONT_SMALL, MATRIX_TRAIL, _MONO
from gatebot.config import APP_NAME, APP_VERSION, REFRESH_INTERVAL
from gatebot.state import app_state

# ── Matrix rain constants ────────────────────────────────────────────────────
_MATRIX_CHARS = (
    "アイウエオカキクケコサシスセソタチツテトナニヌネノ"
    "ハヒフヘホマミムメモヤユヨラリルレロワヲン"
    "0123456789ABCDEF#@!$<>/\\|{}[]"
)
_TRAIL = MATRIX_TRAIL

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
            self.root, bg=BG, height=64, highlightthickness=0
        )
        self._hdr_canvas.pack(fill="x", side="top")
        self._hdr_canvas.bind("<Configure>", self._on_header_resize)

        # Separator — cyan accent line under header
        tk.Frame(self.root, bg="#004466", height=1).pack(fill="x", side="top")

        # Matrix rain state
        self._matrix_cols  = 110
        self._matrix_drops = [random.randint(-6, 0) for _ in range(self._matrix_cols)]
        self._matrix_w     = 1300
        self._matrix_h     = 64
        self._animate_matrix()

    def _on_header_resize(self, event: tk.Event) -> None:
        self._matrix_w    = event.width
        self._matrix_h    = event.height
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
        title = f"  {APP_NAME}  ·  v{APP_VERSION}  "
        # Outer glow (dark offset)
        for dx, dy in [(-2, -2), (2, -2), (-2, 2), (2, 2)]:
            c.create_text(mid_x + dx, mid_y + dy,
                          text=title, fill="#003322",
                          font=(_MONO, 15, "bold"))
        # Inner glow (1px offset, cyan tint)
        for dx, dy in [(-1, 0), (1, 0), (0, -1), (0, 1)]:
            c.create_text(mid_x + dx, mid_y + dy,
                          text=title, fill="#003a4a",
                          font=(_MONO, 15, "bold"))
        # Main title — green
        c.create_text(mid_x, mid_y,
                      text=title, fill=GREEN_HI,
                      font=(_MONO, 15, "bold"))

        self.root.after(65, self._animate_matrix)

    def _build_tabs(self) -> None:
        """Build the 5-tab notebook (added STATS tab)."""
        self.notebook = ttk.Notebook(self.root)
        self.notebook.pack(fill="both", expand=True, padx=0, pady=0)

        # Lazy import tabs here to keep module clean
        from gatebot.ui.tabs.auth import AuthTab
        from gatebot.ui.tabs.bot import BotTab
        from gatebot.ui.tabs.stats import StatsTab
        from gatebot.ui.tabs.log import LogTab

        self.auth_tab   = AuthTab(self.notebook, self.exchange, self.gui_queue)
        self.bot_tab    = BotTab(self.notebook, self.exchange, self.gui_queue, app_state)
        self.stats_tab  = StatsTab(self.notebook, self.exchange, self.gui_queue)
        self.log_tab    = LogTab(self.notebook, self.gui_queue)

        self.notebook.add(self.auth_tab.frame,   text="  ◈  AUTH  ")
        self.notebook.add(self.bot_tab.frame,    text="  ◈  BOT  ")
        self.notebook.add(self.stats_tab.frame,  text="  ◈  STATS  ")
        self.notebook.add(self.log_tab.frame,    text="  ◈  LOG  ")

    def _build_statusbar(self) -> None:
        """Modern terminal status bar at bottom."""
        _BAR_BG = "#070910"

        # Cyan accent line above
        tk.Frame(self.root, bg=CYAN_HI, height=1).pack(fill="x", side="bottom")

        bar = tk.Frame(self.root, bg=_BAR_BG, height=30)
        bar.pack(fill="x", side="bottom")
        bar.pack_propagate(False)

        def _sep():
            tk.Label(bar, text=" ┃ ", fg="#1a2535", bg=_BAR_BG,
                     font=(_MONO, 9)).pack(side="left")

        # Connection dot + text
        self._status_conn = tk.Label(
            bar, text="◉ DISCONNECTED", fg=RED_HI, bg=_BAR_BG,
            font=(_MONO, 9, "bold"), anchor="w",
        )
        self._status_conn.pack(side="left", padx=(10, 0), pady=0)
        _sep()

        # Bot status
        self._status_bot = tk.Label(
            bar, text="BOT: IDLE", fg=GREEN_DIM, bg=_BAR_BG,
            font=(_MONO, 9, "bold"), anchor="w",
        )
        self._status_bot.pack(side="left")
        _sep()

        # Live feed pulse
        self._status_feed = tk.Label(
            bar, text="FEED ░░░░░", fg=GREEN_DIM, bg=_BAR_BG,
            font=(_MONO, 9), anchor="w",
        )
        self._status_feed.pack(side="left")

        # Right side: name · version · clock
        self._clock_lbl = tk.Label(
            bar, text="", fg=CYAN_HI, bg=_BAR_BG,
            font=(_MONO, 9, "bold"), anchor="e",
        )
        self._clock_lbl.pack(side="right", padx=(0, 10))
        tk.Label(bar, text=" ┃ ", fg="#1a2535", bg=_BAR_BG,
                 font=(_MONO, 9)).pack(side="right")
        tk.Label(bar, text=f"{APP_NAME}  v{APP_VERSION}",
                 fg=GREEN_DIM, bg=_BAR_BG, font=(_MONO, 9)).pack(side="right", padx=(0, 4))

        self._tick_clock()
        self._tick_feed()

    def _tick_clock(self) -> None:
        now = datetime.now().strftime("%Y-%m-%d  %H:%M:%S")
        self._clock_lbl.config(text=now)
        self.root.after(1000, self._tick_clock)

    _feed_frames = [
        "FEED ▁▁▁▁▁", "FEED ▂▁▁▁▁", "FEED ▃▂▁▁▁", "FEED ▄▃▂▁▁",
        "FEED ▅▄▃▂▁", "FEED ▆▅▄▃▂", "FEED ▇▆▅▄▃", "FEED █▇▆▅▄",
        "FEED █▇▆▅▄", "FEED ▇▆▅▄▃", "FEED ▆▅▄▃▂", "FEED ▅▄▃▂▁",
        "FEED ▄▃▂▁▁", "FEED ▃▂▁▁▁", "FEED ▂▁▁▁▁", "FEED ▁▁▁▁▁",
    ]
    _feed_idx = 0

    def _tick_feed(self) -> None:
        frame = self._feed_frames[self._feed_idx % len(self._feed_frames)]
        self._status_feed.config(text=frame)
        self._feed_idx += 1
        self.root.after(180, self._tick_feed)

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
                # Scan balance for existing positions immediately after login
                threading.Thread(target=self._scan_open_positions, daemon=True).start()
            else:
                self._status_conn.config(
                    text=f"◉ DISCONNECTED — {text}",
                    fg=RED_HI
                )
            self.auth_tab.on_auth_result(data)

        elif kind == "log":
            self.log_tab.append(str(data))

        elif kind == "ticker_update":
            self.bot_tab.on_ticker_update(data)

        elif kind == "market_update":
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
            # Forward to bot tab (records in trade history, updates session stats)
            self.bot_tab.on_bot_trade(data)
            # Also log it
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

        elif kind == "scanner_update":
            self.bot_tab.on_scan_update(data)

        elif kind == "scanner_trigger":
            open_count = data.get("open_count", 0)
            self._status_bot.config(
                text=f"BOT: ▶ RUNNING  [{open_count}/3]", fg=GREEN_HI
            )
            self.bot_tab.on_scan_update({"phase": "trigger", **data})

        elif kind == "disconnect":
            self._status_conn.config(text="◉ DISCONNECTED", fg=RED_HI)
            self._status_bot.config(text="BOT: IDLE", fg=GREEN_DIM)

    def _scan_open_positions(self) -> None:
        """
        Runs in background after login.
        1. Fetch Gate.io positions (futures) via fetch_positions()
        2. Scan spot balance for non-quote token holdings
        Emits position_update messages so the bot tab shows them immediately.
        """
        _QUOTE = {"USDT", "USDC", "BTC", "ETH", "BNB", "BUSD", "DAI", "EUR", "USD"}

        def _emit_log(msg: str) -> None:
            try:
                self.gui_queue.put_nowait({"type": "log", "data": msg})
            except Exception:
                pass

        def _emit_pos(data: dict) -> None:
            try:
                self.gui_queue.put_nowait({"type": "position_update", "data": data})
            except Exception:
                pass

        found = 0

        # ── 1. Gate.io exchange positions (futures/margin) ──────────────
        try:
            gate_positions = self.exchange.fetch_positions()
            for gp in gate_positions:
                size = float(gp.get("size") or 0)
                if size <= 0:
                    continue
                # Gate.io contract: "ACE_USDT" → CCXT futures symbol: "ACE/USDT:USDT"
                raw = gp.get("contract", "")
                parts = raw.split("_", 1)
                contract = f"{parts[0]}/{parts[1]}:{parts[1]}" if len(parts) == 2 else raw
                entry_price = float(gp.get("entry_price") or 0)
                unrealised_pnl = float(gp.get("unrealised_pnl") or 0)
                leverage = int(gp.get("leverage") or 1)
                try:
                    ticker = self.exchange.fetch_ticker(contract)
                    current_price = float(ticker.get("last") or entry_price)
                except Exception:
                    current_price = entry_price
                # Get contract_size for accurate notional
                try:
                    minfo = self.exchange.get_market_info(contract)
                    cs = float(minfo.get("contract_size") or 1.0)
                except Exception:
                    cs = 1.0
                notional = abs(size) * cs * (entry_price or current_price)
                pnl_pct = (unrealised_pnl / notional * 100) if notional else 0
                _emit_pos({
                    "symbol": contract,
                    "side": "BUY",
                    "qty": size,
                    "entry": entry_price,
                    "current": current_price,
                    "pnl_usd": unrealised_pnl,
                    "pnl_pct": pnl_pct,
                    "sl_price": None,
                    "tp_price": None,
                    "leverage": leverage,
                    "recovered": True,
                })
                _emit_log(f"[PORTFOLIO] Futures position: {size} {contract} @ ${entry_price:.4f} | PnL: ${unrealised_pnl:.4f}")
                found += 1
        except Exception as e:
            _emit_log(f"[PORTFOLIO] Futures scan skipped: {e}")

        # ── 2. Spot balance — non-quote token holdings ───────────────────
        try:
            balance = self.exchange.fetch_balance()
            for currency, info in balance.items():
                if currency in _QUOTE:
                    continue
                total = float(info.get("total") or info.get("free") or 0)
                if total <= 0:
                    continue
                symbol = f"{currency}/USDT"
                try:
                    ticker = self.exchange.fetch_ticker(symbol)
                    current_price = float(ticker.get("last") or 0)
                    if not current_price:
                        continue
                    
                    # Get ACTUAL average cost from API
                    avg_cost = current_price  # Default fallback
                    cost_basis = total * current_price
                    pnl_usd = 0.0
                    pnl_pct = 0.0
                    
                    try:
                        cost_info = self.exchange.get_average_cost(symbol)
                        if 'average_cost' in cost_info:
                            avg_cost = cost_info['average_cost']
                            cost_basis = cost_info['total_cost']
                            current_value = total * current_price
                            pnl_usd = current_value - cost_basis
                            pnl_pct = (pnl_usd / cost_basis * 100) if cost_basis > 0 else 0
                            _emit_log(f"[PORTFOLIO] {symbol}: Avg Cost=${avg_cost:.4f}, PnL=${pnl_usd:.2f} ({pnl_pct:+.2f}%)")
                    except Exception as cost_err:
                        _emit_log(f"[PORTFOLIO] {symbol}: Using current price (avg cost fetch failed: {cost_err})")
                    
                    notional = total * current_price
                    if notional < 2.0:   # ignore dust
                        continue
                    found += 1
                    _emit_pos({
                        "symbol": symbol,
                        "side": "BUY",
                        "qty": total,
                        "entry": avg_cost,  # Use REAL avg cost
                        "current": current_price,
                        "pnl_usd": pnl_usd,
                        "pnl_pct": pnl_pct,
                        "sl_price": None,
                        "tp_price": None,
                        "recovered": True,
                    })
                    _emit_log(f"[HOLDINGS] {symbol}: {total:.6f} {currency} ≈ ${notional:.2f} @ ${current_price:.4f} | PnL: ${pnl_usd:.2f} ({pnl_pct:+.2f}%)")
                except Exception:
                    continue
        except Exception as e:
            _emit_log(f"[PORTFOLIO] Balance scan error: {e}")

        if found == 0:
            _emit_log("[HOLDINGS] No exchange holdings found")
        else:
            _emit_log(f"[HOLDINGS] ✅ Found {found} holding(s) — shown in BOT tab")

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
