"""
gatebot/ui/tabs/auth.py
Retro terminal — API key authentication tab.
"""

import queue
import threading
import tkinter as tk
from tkinter import ttk

from gatebot.exchange.wrapper import ExchangeWrapper
from gatebot.ui.style import (
    BG, BG_PANEL, BG_INPUT, GREEN_HI, GREEN_MID, GREEN_DIM,
    RED_HI, YELLOW_HI, FONT_BODY, FONT_SMALL, FONT_MONO,
)
from gatebot.config import PRODUCT_TYPES

try:
    from gatebot.utils.credentials import load_credentials, save_credentials
    CREDS_AVAILABLE = True
except ImportError:
    CREDS_AVAILABLE = False

BANNER = """\
 ██████╗  █████╗ ████████╗███████╗   ██╗ ██████╗
██╔════╝ ██╔══██╗╚══██╔══╝██╔════╝   ██║██╔═══██╗
██║  ███╗███████║   ██║   █████╗     ██║██║   ██║
██║   ██║██╔══██║   ██║   ██╔══╝     ██║██║   ██║
╚██████╔╝██║  ██║   ██║   ███████╗   ██║╚██████╔╝
 ╚═════╝ ╚═╝  ╚═╝   ╚═╝   ╚══════╝   ╚═╝ ╚═════╝\
"""


class AuthTab:
    """Authentication / connection tab."""

    def __init__(self, parent: ttk.Notebook, exchange: ExchangeWrapper, gui_queue: queue.Queue) -> None:
        self.exchange = exchange
        self.gui_queue = gui_queue
        self.frame = ttk.Frame(parent)
        self._build()

    # ------------------------------------------------------------------ #
    # BUILD UI
    # ------------------------------------------------------------------ #

    def _build(self) -> None:
        outer = tk.Frame(self.frame, bg=BG)
        outer.pack(fill="both", expand=True)

        col = tk.Frame(outer, bg=BG)
        col.place(relx=0.5, rely=0.5, anchor="center")

        tk.Label(
            col, text=BANNER, fg=GREEN_HI, bg=BG,
            font=("Courier", 10, "bold"), justify="center"
        ).pack(pady=(0, 4))

        tk.Label(
            col, text="GATE.IO PROFESSIONAL TRADING TERMINAL",
            fg=GREEN_MID, bg=BG, font=("Courier", 11, "bold")
        ).pack()

        tk.Frame(col, bg=GREEN_DIM, height=1).pack(fill="x", pady=12)

        # Mode toggle
        mode_row = tk.Frame(col, bg=BG)
        mode_row.pack(pady=4)
        tk.Label(mode_row, text="MODE:", fg=GREEN_MID, bg=BG, font=FONT_SMALL, width=14, anchor="e").pack(side="left")
        self._mode_var = tk.StringVar(value="testnet")
        for val, lbl, color in [("testnet", "[ TESTNET ]", GREEN_HI), ("live", "[ LIVE ]", YELLOW_HI)]:
            tk.Radiobutton(
                mode_row, text=lbl, variable=self._mode_var, value=val,
                fg=color, bg=BG, selectcolor=BG_INPUT,
                activebackground=BG, activeforeground=GREEN_HI, font=FONT_BODY,
                command=self._on_mode_change,
            ).pack(side="left", padx=6)

        # Product type
        prod_row = tk.Frame(col, bg=BG)
        prod_row.pack(pady=4)
        tk.Label(prod_row, text="PRODUCT:", fg=GREEN_MID, bg=BG, font=FONT_SMALL, width=14, anchor="e").pack(side="left")
        self._product_var = tk.StringVar(value="spot")
        ttk.Combobox(
            prod_row, textvariable=self._product_var,
            values=PRODUCT_TYPES, state="readonly", width=18
        ).pack(side="left", padx=6)

        # API Key
        key_row = tk.Frame(col, bg=BG)
        key_row.pack(pady=4)
        tk.Label(key_row, text="API KEY:", fg=GREEN_MID, bg=BG, font=FONT_SMALL, width=14, anchor="e").pack(side="left")
        self._key_var = tk.StringVar()
        tk.Entry(
            key_row, textvariable=self._key_var, width=42,
            bg=BG_INPUT, fg=GREEN_HI, insertbackground=GREEN_HI,
            font=FONT_MONO, relief="flat", bd=1,
            highlightbackground=GREEN_DIM, highlightcolor=GREEN_MID, highlightthickness=1
        ).pack(side="left", padx=6)

        # API Secret
        sec_row = tk.Frame(col, bg=BG)
        sec_row.pack(pady=4)
        tk.Label(sec_row, text="API SECRET:", fg=GREEN_MID, bg=BG, font=FONT_SMALL, width=14, anchor="e").pack(side="left")
        self._secret_var = tk.StringVar()
        self._sec_entry = tk.Entry(
            sec_row, textvariable=self._secret_var, show="●", width=42,
            bg=BG_INPUT, fg=GREEN_HI, insertbackground=GREEN_HI,
            font=FONT_MONO, relief="flat", bd=1,
            highlightbackground=GREEN_DIM, highlightcolor=GREEN_MID, highlightthickness=1
        )
        self._sec_entry.pack(side="left", padx=6)
        self._show_secret = False
        tk.Button(
            sec_row, text="◉", fg=GREEN_DIM, bg=BG, relief="flat",
            activebackground=BG, activeforeground=GREEN_HI,
            font=FONT_SMALL, bd=0, command=self._toggle_secret,
        ).pack(side="left", padx=2)

        # Master password (for saved creds)
        pw_row = tk.Frame(col, bg=BG)
        pw_row.pack(pady=4)
        tk.Label(pw_row, text="MASTER PW:", fg=GREEN_MID, bg=BG, font=FONT_SMALL, width=14, anchor="e").pack(side="left")
        self._pw_var = tk.StringVar()
        tk.Entry(
            pw_row, textvariable=self._pw_var, show="●", width=28,
            bg=BG_INPUT, fg=GREEN_HI, insertbackground=GREEN_HI,
            font=FONT_MONO, relief="flat", bd=1,
            highlightbackground=GREEN_DIM, highlightcolor=GREEN_MID, highlightthickness=1
        ).pack(side="left", padx=6)
        self._save_creds_var = tk.BooleanVar(value=False)
        tk.Checkbutton(
            pw_row, text="SAVE", variable=self._save_creds_var,
            fg=GREEN_MID, bg=BG, selectcolor=BG_INPUT,
            activebackground=BG, activeforeground=GREEN_HI, font=FONT_SMALL,
        ).pack(side="left", padx=4)

        tk.Frame(col, bg=GREEN_DIM, height=1).pack(fill="x", pady=12)

        # Buttons
        btn_row = tk.Frame(col, bg=BG)
        btn_row.pack()

        self._connect_btn = tk.Button(
            btn_row, text="[ CONNECT ]",
            fg=GREEN_HI, bg=BG_PANEL,
            activebackground=GREEN_DIM, activeforeground=GREEN_HI,
            font=("Courier", 11, "bold"), relief="flat", bd=1,
            highlightbackground=GREEN_MID, highlightthickness=1,
            padx=14, pady=6, command=self._connect,
        )
        self._connect_btn.pack(side="left", padx=8)

        self._disconnect_btn = tk.Button(
            btn_row, text="[ DISCONNECT ]",
            fg=RED_HI, bg=BG_PANEL,
            activebackground="#1a0000", activeforeground=RED_HI,
            font=("Courier", 11, "bold"), relief="flat", bd=1,
            highlightbackground="#550000", highlightthickness=1,
            padx=14, pady=6, command=self._disconnect, state="disabled",
        )
        self._disconnect_btn.pack(side="left", padx=8)

        if CREDS_AVAILABLE:
            tk.Button(
                btn_row, text="[ LOAD SAVED ]",
                fg=YELLOW_HI, bg=BG_PANEL,
                activebackground=BG, activeforeground=YELLOW_HI,
                font=("Courier", 10, "bold"), relief="flat", bd=1,
                highlightbackground=GREEN_DIM, highlightthickness=1,
                padx=10, pady=6, command=self._load_saved,
            ).pack(side="left", padx=8)

        self._status_lbl = tk.Label(
            col, text="● DISCONNECTED", fg=RED_HI, bg=BG, font=FONT_BODY
        )
        self._status_lbl.pack(pady=14)

        self._warn_lbl = tk.Label(col, text="", fg=YELLOW_HI, bg=BG, font=FONT_SMALL)
        self._warn_lbl.pack()

    # ------------------------------------------------------------------ #
    # ACTIONS
    # ------------------------------------------------------------------ #

    def _on_mode_change(self) -> None:
        if self._mode_var.get() == "live":
            self._warn_lbl.config(text="⚠  LIVE MODE — real funds at risk. Use testnet for testing.")
        else:
            self._warn_lbl.config(text="")

    def _toggle_secret(self) -> None:
        self._show_secret = not self._show_secret
        self._sec_entry.config(show="" if self._show_secret else "●")

    def _connect(self) -> None:
        api_key = self._key_var.get().strip()
        api_secret = self._secret_var.get().strip()
        testnet = self._mode_var.get() == "testnet"
        product_type = self._product_var.get()

        if not api_key or not api_secret:
            self._status_lbl.config(text="✗ API key and secret required", fg=RED_HI)
            return

        self._status_lbl.config(text="○ Connecting...", fg=YELLOW_HI)
        self._connect_btn.config(state="disabled")

        if self._save_creds_var.get() and CREDS_AVAILABLE:
            pw = self._pw_var.get()
            if pw:
                try:
                    save_credentials(api_key, api_secret,
                                     "testnet" if testnet else "live",
                                     product_type, pw)
                except Exception:
                    pass

        threading.Thread(
            target=self._do_connect,
            args=(api_key, api_secret, testnet, product_type),
            daemon=True
        ).start()

    def _do_connect(self, api_key: str, api_secret: str, testnet: bool, product_type: str) -> None:
        ok, msg = self.exchange.connect(api_key, api_secret, testnet, product_type)
        mode_str = f"{'testnet' if testnet else 'LIVE'} / {product_type}"
        pairs = len(self.exchange.get_markets())
        self.gui_queue.put_nowait({
            "type": "auth_result",
            "data": {"ok": ok, "text": msg, "mode": mode_str, "pairs": pairs}
        })

    def _disconnect(self) -> None:
        self.exchange.disconnect()
        self.gui_queue.put_nowait({"type": "disconnect", "data": {}})

    def _load_saved(self) -> None:
        pw = self._pw_var.get()
        if not pw:
            self._status_lbl.config(text="✗ Enter master password first", fg=YELLOW_HI)
            return
        try:
            creds = load_credentials(pw)
            if creds:
                self._key_var.set(creds.get("api_key", ""))
                self._secret_var.set(creds.get("api_secret", ""))
                self._mode_var.set(creds.get("mode", "testnet"))
                self._on_mode_change()
                self._product_var.set(creds.get("product_type", "spot"))
                self._status_lbl.config(text="✓ Credentials loaded — press CONNECT", fg=GREEN_HI)
            else:
                self._status_lbl.config(text="✗ Wrong password or no saved credentials", fg=RED_HI)
        except Exception as e:
            self._status_lbl.config(text=f"✗ Load error: {e}", fg=RED_HI)

    def on_auth_result(self, data: dict) -> None:
        """Called from main thread via gui_queue dispatch."""
        ok = data.get("ok", False)
        text = data.get("text", "")
        mode = data.get("mode", "")
        pairs = data.get("pairs", 0)
        if ok:
            self._status_lbl.config(
                text=f"● CONNECTED — {mode} — {pairs} pairs", fg=GREEN_HI
            )
            self._connect_btn.config(state="disabled")
            self._disconnect_btn.config(state="normal")
        else:
            self._status_lbl.config(text=f"✗ {text}", fg=RED_HI)
            self._connect_btn.config(state="normal")
            self._disconnect_btn.config(state="disabled")
