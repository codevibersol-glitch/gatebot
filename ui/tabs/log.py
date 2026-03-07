"""
gatebot/ui/tabs/log.py
Retro terminal — scrolling trade/event log.
"""

import queue
from datetime import datetime
import tkinter as tk
from tkinter import ttk

from gatebot.ui.style import (
    BG, BG_PANEL, GREEN_HI, GREEN_MID, GREEN_DIM,
    RED_HI, YELLOW_HI, CYAN_HI, FONT_SMALL, FONT_MONO,
)
from gatebot.config import MAX_LOG_LINES


class LogTab:
    """Terminal-style scrolling log viewer."""

    def __init__(self, parent: ttk.Notebook, gui_queue: queue.Queue) -> None:
        self.gui_queue = gui_queue
        self.frame = ttk.Frame(parent)
        self._line_count = 0
        self._build()

    # ------------------------------------------------------------------ #
    # BUILD UI
    # ------------------------------------------------------------------ #

    def _build(self) -> None:
        # ── Header bar ────────────────────────────────────────────────────
        toolbar = tk.Frame(self.frame, bg="#080c14",
                           highlightbackground=GREEN_DIM, highlightthickness=1)
        toolbar.pack(fill="x")

        # Left accent + title
        tk.Frame(toolbar, bg=CYAN_HI, width=3).pack(side="left", fill="y")
        tk.Label(toolbar, text="  ◈ SYSTEM LOG  ", fg=CYAN_HI, bg="#080c14",
                 font=(*FONT_MONO[:1], 10, "bold")).pack(side="left", pady=6)

        # Right side controls
        tk.Button(
            toolbar, text="[ CLEAR ]",
            fg=RED_HI, bg="#080c14",
            activebackground="#110000", activeforeground=RED_HI,
            font=FONT_SMALL, relief="flat",
            highlightbackground="#440000", highlightthickness=1,
            padx=8, pady=3, command=self.clear,
        ).pack(side="right", padx=8, pady=4)

        self._line_lbl = tk.Label(
            toolbar, text="0 lines", fg=GREEN_DIM, bg="#080c14", font=FONT_SMALL
        )
        self._line_lbl.pack(side="right", padx=8)

        # Text area with scrollbar
        text_frame = tk.Frame(self.frame, bg=BG)
        text_frame.pack(fill="both", expand=True, padx=0, pady=0)

        self._text = tk.Text(
            text_frame,
            bg=BG, fg=GREEN_HI,
            font=FONT_MONO,
            relief="flat",
            bd=0,
            insertbackground=GREEN_HI,
            selectbackground=GREEN_DIM,
            selectforeground=GREEN_HI,
            wrap="word",
            state="disabled",
            cursor="arrow",
        )

        scroll = ttk.Scrollbar(text_frame, orient="vertical", command=self._text.yview)
        self._text.configure(yscrollcommand=scroll.set)

        scroll.pack(side="right", fill="y")
        self._text.pack(side="left", fill="both", expand=True, padx=2)

        # Color tags
        self._text.tag_configure("normal",  foreground=GREEN_HI)
        self._text.tag_configure("dim",     foreground=GREEN_DIM)
        self._text.tag_configure("warn",    foreground=YELLOW_HI)
        self._text.tag_configure("error",   foreground=RED_HI)
        self._text.tag_configure("success", foreground=GREEN_HI)
        self._text.tag_configure("ts",      foreground=GREEN_DIM)

        # Startup message
        self.append("GATE.IO TERMINAL — LOG INITIALIZED")
        self.append(f"{'─' * 60}")

    # ------------------------------------------------------------------ #
    # PUBLIC API
    # ------------------------------------------------------------------ #

    def append(self, msg: str) -> None:
        """Append a log line (call from main thread only)."""
        ts = datetime.now().strftime("%H:%M:%S")

        # Pick tag by content
        lower = msg.lower()
        if any(w in lower for w in ("error", "✗", "failed", "exception")):
            tag = "error"
        elif any(w in lower for w in ("warn", "⚠", "[warn]")):
            tag = "warn"
        elif any(w in lower for w in ("connected", "✓", "enter", "exit", "start")):
            tag = "success"
        else:
            tag = "normal"

        self._text.config(state="normal")
        self._text.insert("end", f"[{ts}] ", ("ts",))
        self._text.insert("end", f"{msg}\n", (tag,))
        self._line_count += 1

        # Trim to MAX_LOG_LINES
        if self._line_count > MAX_LOG_LINES:
            self._text.delete("1.0", "2.0")
            self._line_count -= 1

        self._text.see("end")
        self._text.config(state="disabled")
        self._line_lbl.config(text=f"{self._line_count} lines")

    def clear(self) -> None:
        self._text.config(state="normal")
        self._text.delete("1.0", "end")
        self._line_count = 0
        self._text.config(state="disabled")
        self._line_lbl.config(text="0 lines")
        self.append("Log cleared.")
