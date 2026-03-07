"""
gatebot/ui/style.py
Modern dark terminal theme — deep navy-black backgrounds, cyan data accents,
phosphor-green brand color. Fast and clean; no heavyweight effects.
"""
import platform
import tkinter as tk
from tkinter import ttk

# ── Font selection ──────────────────────────────────────────────────────────────
# Pick the best crisp monospace font for the platform — no Tk() required.
_sys = platform.system()
if _sys == "Darwin":
    _MONO = "Menlo"          # macOS system terminal font
elif _sys == "Windows":
    _MONO = "Consolas"       # Windows — clean and readable
else:
    _MONO = "Courier"        # Linux / fallback

MONO = _MONO   # public alias for use in tabs

# ── Palette ────────────────────────────────────────────────────────────────────
# Three-level background hierarchy — each level is visually distinct.
BG          = "#0c0e18"    # main background  (deep space blue-black)
BG_PANEL    = "#111827"    # panel / card surfaces
BG_INPUT    = "#080b14"    # input fields (darkest)

# Brand green — primary interactive color
GREEN_HI    = "#00ff88"    # bright teal-green  — headlines / active state
GREEN_MID   = "#00cc66"    # medium green       — secondary text / icons
GREEN_DIM   = "#0d4a2f"    # dark green         — borders / inactive elements
GREEN_SEL   = "#041910"    # deep green         — selection / hover background

# Data cyan — prices, numbers, live values  (separate from brand green)
CYAN_HI     = "#00d4ff"    # bright cyan        — current price / key data
CYAN_DIM    = "#0a3a4a"    # dark cyan          — cyan borders

# Semantic colors
RED_HI      = "#ff4b4b"    # loss / sell / error
YELLOW_HI   = "#ffaa00"    # warning / scanning / neutral
WHITE_DIM   = "#8b9eb7"    # secondary labels   (slate blue-gray)

CURSOR      = "#00ff88"    # cursor / caret

# ── Fonts ──────────────────────────────────────────────────────────────────────
FONT_BODY   = (_MONO, 10)
FONT_SMALL  = (_MONO, 9)
FONT_LARGE  = (_MONO, 13, "bold")
FONT_TITLE  = (_MONO, 16, "bold")
FONT_MONO   = (_MONO, 10)
FONT_PRICE  = (_MONO, 17, "bold")   # big live price on position cards

# ── Chart colors (market tab — untouched) ─────────────────────────────────────
CHART_BG    = "#080b14"
CHART_GRID  = "#111827"
CANDLE_BULL = "#00ff88"
CANDLE_BEAR = "#ff4b4b"
CHART_LINE  = "#00cc66"
CHART_TEXT  = "#00ff88"

# ── Matrix rain trail (used by app.py header animation) ───────────────────────
MATRIX_TRAIL = [
    "#00ff88",   # head — brightest
    "#00cc66",
    "#008844",
    "#005530",
    "#002e1a",
    "#00160c",   # tail — nearly invisible
]


def apply_style(root: tk.Tk) -> None:
    """Apply modern dark terminal theme to all ttk widgets."""
    root.configure(bg=BG)
    root.option_add("*background",          BG)
    root.option_add("*foreground",          GREEN_HI)
    root.option_add("*font",                FONT_BODY)
    root.option_add("*highlightBackground", BG)
    root.option_add("*highlightColor",      GREEN_DIM)
    root.option_add("*insertBackground",    CURSOR)
    root.option_add("*selectBackground",    GREEN_SEL)
    root.option_add("*selectForeground",    GREEN_HI)

    style = ttk.Style(root)
    style.theme_use("clam")

    # ── Base ──────────────────────────────────────────────────────────────────
    style.configure(".",
        background    = BG,
        foreground    = GREEN_HI,
        font          = FONT_BODY,
        fieldbackground = BG_INPUT,
        bordercolor   = GREEN_DIM,
        focuscolor    = GREEN_HI,
        selectbackground = GREEN_SEL,
        selectforeground = GREEN_HI,
        troughcolor   = BG,
        lightcolor    = BG_PANEL,
        darkcolor     = BG,
        relief        = "flat",
    )

    # ── TFrame ────────────────────────────────────────────────────────────────
    style.configure("TFrame",       background=BG)
    style.configure("Panel.TFrame", background=BG_PANEL, relief="flat")

    # ── TLabel ────────────────────────────────────────────────────────────────
    style.configure("TLabel",        background=BG, foreground=GREEN_HI,  font=FONT_BODY)
    style.configure("Title.TLabel",  background=BG, foreground=GREEN_HI,  font=FONT_TITLE)
    style.configure("Large.TLabel",  background=BG, foreground=GREEN_HI,  font=FONT_LARGE)
    style.configure("Dim.TLabel",    background=BG, foreground=GREEN_MID, font=FONT_SMALL)
    style.configure("Red.TLabel",    background=BG, foreground=RED_HI,    font=FONT_BODY)
    style.configure("Yellow.TLabel", background=BG, foreground=YELLOW_HI, font=FONT_BODY)
    style.configure("Value.TLabel",  background=BG, foreground=CYAN_HI,   font=FONT_BODY)
    style.configure("Cyan.TLabel",   background=BG, foreground=CYAN_HI,   font=FONT_BODY)

    # ── TButton ───────────────────────────────────────────────────────────────
    style.configure("TButton",
        background  = BG_PANEL,
        foreground  = GREEN_HI,
        font        = FONT_BODY,
        bordercolor = GREEN_DIM,
        relief      = "flat",
        padding     = (10, 5),
    )
    style.map("TButton",
        background=[("active", GREEN_SEL),  ("pressed", "#020e08")],
        foreground=[("active", GREEN_HI),   ("disabled", GREEN_DIM)],
        relief    =[("pressed", "sunken")],
        bordercolor=[("active", GREEN_MID)],
    )

    style.configure("Green.TButton",
        background  = "#051a0d",
        foreground  = GREEN_HI,
        font        = (_MONO, 10, "bold"),
        bordercolor = GREEN_MID,
        padding     = (12, 6),
    )
    style.map("Green.TButton",
        background=[("active", GREEN_DIM), ("pressed", "#020e08")],
        foreground=[("active", GREEN_HI)],
        bordercolor=[("active", GREEN_HI)],
    )

    style.configure("Red.TButton",
        background  = "#1a0808",
        foreground  = RED_HI,
        font        = (_MONO, 10, "bold"),
        bordercolor = "#5a1010",
        padding     = (12, 6),
    )
    style.map("Red.TButton",
        background=[("active", "#2a0a0a"), ("pressed", "#110505")],
        foreground=[("active", RED_HI)],
        bordercolor=[("active", RED_HI)],
    )

    # ── TEntry ────────────────────────────────────────────────────────────────
    style.configure("TEntry",
        fieldbackground = BG_INPUT,
        foreground      = CYAN_HI,
        insertcolor     = CURSOR,
        selectbackground = GREEN_SEL,
        selectforeground = GREEN_HI,
        bordercolor     = GREEN_DIM,
        font            = FONT_MONO,
        relief          = "flat",
        padding         = (6, 4),
    )
    style.map("TEntry",
        bordercolor    =[("focus", GREEN_MID)],
        fieldbackground=[("focus", "#0a0f1e")],
    )

    # ── TCombobox ─────────────────────────────────────────────────────────────
    style.configure("TCombobox",
        fieldbackground = BG_INPUT,
        background      = BG_PANEL,
        foreground      = CYAN_HI,
        selectbackground = GREEN_SEL,
        selectforeground = GREEN_HI,
        arrowcolor      = GREEN_MID,
        bordercolor     = GREEN_DIM,
        font            = FONT_MONO,
    )
    style.map("TCombobox",
        fieldbackground=[("readonly", BG_INPUT)],
        foreground     =[("readonly", CYAN_HI)],
        bordercolor    =[("focus", GREEN_MID)],
    )

    # ── TCheckbutton / TRadiobutton ───────────────────────────────────────────
    for widget in ("TCheckbutton", "TRadiobutton"):
        style.configure(widget,
            background     = BG,
            foreground     = GREEN_HI,
            indicatorcolor = BG_INPUT,
            font           = FONT_BODY,
        )
        style.map(widget,
            indicatorcolor=[("selected", GREEN_HI), ("active", GREEN_DIM)],
            background    =[("active", BG)],
        )

    # ── TNotebook ─────────────────────────────────────────────────────────────
    style.configure("TNotebook",
        background  = BG,
        bordercolor = GREEN_DIM,
        tabmargins  = [0, 2, 0, 0],
    )
    style.configure("TNotebook.Tab",
        background  = "#0a0c16",
        foreground  = GREEN_DIM,
        font        = (_MONO, 10, "bold"),
        padding     = [20, 7],
        bordercolor = GREEN_DIM,
    )
    style.map("TNotebook.Tab",
        background  =[("selected", BG_PANEL), ("active", "#0f1520")],
        foreground  =[("selected", GREEN_HI), ("active", GREEN_MID)],
        expand      =[("selected", [2, 2, 2, 0])],
        bordercolor =[("selected", GREEN_MID)],
    )

    # ── Treeview ──────────────────────────────────────────────────────────────
    style.configure("Treeview",
        background      = BG_PANEL,
        foreground      = GREEN_HI,
        fieldbackground = BG_PANEL,
        font            = FONT_MONO,
        rowheight       = 24,
        bordercolor     = GREEN_DIM,
        relief          = "flat",
    )
    style.configure("Treeview.Heading",
        background  = "#0a0c16",
        foreground  = CYAN_HI,
        font        = (_MONO, 9, "bold"),
        bordercolor = GREEN_DIM,
        relief      = "flat",
        padding     = (8, 4),
    )
    style.map("Treeview",
        background=[("selected", "#0a2240")],
        foreground=[("selected", CYAN_HI)],
    )
    style.map("Treeview.Heading",
        background=[("active", GREEN_SEL)],
        foreground=[("active", GREEN_HI)],
    )

    # ── TScrollbar ────────────────────────────────────────────────────────────
    style.configure("TScrollbar",
        background  = "#0f1520",
        troughcolor = BG,
        arrowcolor  = GREEN_DIM,
        bordercolor = BG,
        relief      = "flat",
        arrowsize   = 10,
    )
    style.map("TScrollbar",
        background=[("active", GREEN_DIM)],
        arrowcolor=[("active", GREEN_MID)],
    )

    # ── TLabelframe ───────────────────────────────────────────────────────────
    style.configure("TLabelframe",
        background  = BG,
        bordercolor = GREEN_DIM,
        relief      = "solid",
    )
    style.configure("TLabelframe.Label",
        background = BG,
        foreground = GREEN_MID,
        font       = (_MONO, 9, "bold"),
    )

    # ── TSeparator ────────────────────────────────────────────────────────────
    style.configure("TSeparator", background=GREEN_DIM)

    # ── TProgressbar ──────────────────────────────────────────────────────────
    style.configure("TProgressbar",
        background  = GREEN_MID,
        troughcolor = BG_PANEL,
        bordercolor = GREEN_DIM,
        thickness   = 6,
    )
