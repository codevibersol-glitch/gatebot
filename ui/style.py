"""
gatebot/ui/style.py
Retro phosphor-green CRT terminal theme.
"""
import tkinter as tk
from tkinter import ttk

# ── Palette ────────────────────────────────────────────────────────────────────
BG          = "#0d0d0d"    # near-black background
BG_PANEL    = "#0a0f0a"    # slightly green-tinted panel bg
BG_INPUT    = "#040804"    # input field background

GREEN_HI    = "#00ff41"    # bright green — primary text / highlights
GREEN_MID   = "#00cc33"    # medium green — secondary text
GREEN_DIM   = "#005500"    # dim green — borders / inactive elements
GREEN_SEL   = "#003300"    # selection background

RED_HI      = "#ff3333"    # red — sell / loss
YELLOW_HI   = "#ffcc00"    # amber — warnings / neutral
WHITE_DIM   = "#aaffaa"    # faint green-white — data values
CURSOR      = "#00ff41"    # cursor / caret color

# ── Fonts ──────────────────────────────────────────────────────────────────────
FONT_BODY   = ("Courier", 10)
FONT_SMALL  = ("Courier", 9)
FONT_LARGE  = ("Courier", 13, "bold")
FONT_TITLE  = ("Courier", 16, "bold")
FONT_MONO   = ("Courier", 10)

# ── Chart colors (used by market tab) ─────────────────────────────────────────
CHART_BG    = "#040804"
CHART_GRID  = "#0d1a0d"
CANDLE_BULL = "#00ff41"
CANDLE_BEAR = "#ff3333"
CHART_LINE  = "#00cc33"
CHART_TEXT  = "#00ff41"


def apply_style(root: tk.Tk) -> None:
    """Apply retro CRT terminal theme to all ttk widgets."""
    root.configure(bg=BG)
    root.option_add("*background", BG)
    root.option_add("*foreground", GREEN_HI)
    root.option_add("*font", FONT_BODY)
    root.option_add("*highlightBackground", BG)
    root.option_add("*highlightColor", GREEN_DIM)
    root.option_add("*insertBackground", CURSOR)
    root.option_add("*selectBackground", GREEN_SEL)
    root.option_add("*selectForeground", GREEN_HI)

    style = ttk.Style(root)
    style.theme_use("clam")

    # ── Base ──────────────────────────────────────────────────────────────────
    style.configure(".",
        background=BG,
        foreground=GREEN_HI,
        font=FONT_BODY,
        fieldbackground=BG_INPUT,
        bordercolor=GREEN_DIM,
        focuscolor=GREEN_HI,
        selectbackground=GREEN_SEL,
        selectforeground=GREEN_HI,
        troughcolor=BG,
        lightcolor=BG,
        darkcolor=BG,
        relief="flat",
    )

    # ── TFrame ────────────────────────────────────────────────────────────────
    style.configure("TFrame", background=BG)
    style.configure("Panel.TFrame", background=BG_PANEL, relief="flat")

    # ── TLabel ────────────────────────────────────────────────────────────────
    style.configure("TLabel", background=BG, foreground=GREEN_HI, font=FONT_BODY)
    style.configure("Title.TLabel", background=BG, foreground=GREEN_HI, font=FONT_TITLE)
    style.configure("Large.TLabel", background=BG, foreground=GREEN_HI, font=FONT_LARGE)
    style.configure("Dim.TLabel", background=BG, foreground=GREEN_MID, font=FONT_SMALL)
    style.configure("Red.TLabel", background=BG, foreground=RED_HI, font=FONT_BODY)
    style.configure("Yellow.TLabel", background=BG, foreground=YELLOW_HI, font=FONT_BODY)
    style.configure("Value.TLabel", background=BG, foreground=WHITE_DIM, font=FONT_BODY)

    # ── TButton ───────────────────────────────────────────────────────────────
    style.configure("TButton",
        background=BG_PANEL,
        foreground=GREEN_HI,
        font=FONT_BODY,
        bordercolor=GREEN_DIM,
        relief="flat",
        padding=(8, 4),
    )
    style.map("TButton",
        background=[("active", GREEN_DIM), ("pressed", GREEN_SEL)],
        foreground=[("active", GREEN_HI), ("disabled", GREEN_DIM)],
        relief=[("pressed", "sunken")],
    )

    style.configure("Green.TButton",
        background=GREEN_SEL,
        foreground=GREEN_HI,
        font=("Courier", 10, "bold"),
        bordercolor=GREEN_MID,
        padding=(10, 5),
    )
    style.map("Green.TButton",
        background=[("active", GREEN_DIM), ("pressed", "#002200")],
        foreground=[("active", GREEN_HI)],
    )

    style.configure("Red.TButton",
        background="#1a0000",
        foreground=RED_HI,
        font=("Courier", 10, "bold"),
        bordercolor="#550000",
        padding=(10, 5),
    )
    style.map("Red.TButton",
        background=[("active", "#330000"), ("pressed", "#110000")],
        foreground=[("active", RED_HI)],
    )

    # ── TEntry ────────────────────────────────────────────────────────────────
    style.configure("TEntry",
        fieldbackground=BG_INPUT,
        foreground=GREEN_HI,
        insertcolor=CURSOR,
        selectbackground=GREEN_SEL,
        selectforeground=GREEN_HI,
        bordercolor=GREEN_DIM,
        font=FONT_MONO,
        relief="flat",
    )
    style.map("TEntry",
        bordercolor=[("focus", GREEN_MID)],
        fieldbackground=[("focus", "#050e05")],
    )

    # ── TCombobox ─────────────────────────────────────────────────────────────
    style.configure("TCombobox",
        fieldbackground=BG_INPUT,
        background=BG_PANEL,
        foreground=GREEN_HI,
        selectbackground=GREEN_SEL,
        selectforeground=GREEN_HI,
        arrowcolor=GREEN_MID,
        bordercolor=GREEN_DIM,
        font=FONT_MONO,
    )
    style.map("TCombobox",
        fieldbackground=[("readonly", BG_INPUT)],
        foreground=[("readonly", GREEN_HI)],
        bordercolor=[("focus", GREEN_MID)],
    )

    # ── TCheckbutton ──────────────────────────────────────────────────────────
    style.configure("TCheckbutton",
        background=BG,
        foreground=GREEN_HI,
        indicatorcolor=BG_INPUT,
        font=FONT_BODY,
    )
    style.map("TCheckbutton",
        indicatorcolor=[("selected", GREEN_HI), ("active", GREEN_DIM)],
        background=[("active", BG)],
    )

    # ── TRadiobutton ──────────────────────────────────────────────────────────
    style.configure("TRadiobutton",
        background=BG,
        foreground=GREEN_HI,
        indicatorcolor=BG_INPUT,
        font=FONT_BODY,
    )
    style.map("TRadiobutton",
        indicatorcolor=[("selected", GREEN_HI), ("active", GREEN_DIM)],
        background=[("active", BG)],
    )

    # ── TNotebook ─────────────────────────────────────────────────────────────
    style.configure("TNotebook",
        background=BG,
        bordercolor=GREEN_DIM,
        tabmargins=[0, 0, 0, 0],
    )
    style.configure("TNotebook.Tab",
        background="#050f05",
        foreground=GREEN_DIM,
        font=("Courier", 11, "bold"),
        padding=[16, 6],
        bordercolor=GREEN_DIM,
    )
    style.map("TNotebook.Tab",
        background=[("selected", "#001a00"), ("active", GREEN_SEL)],
        foreground=[("selected", GREEN_HI), ("active", GREEN_MID)],
        expand=[("selected", [1, 1, 1, 0])],
    )

    # ── Treeview ──────────────────────────────────────────────────────────────
    style.configure("Treeview",
        background=BG_PANEL,
        foreground=GREEN_HI,
        fieldbackground=BG_PANEL,
        font=FONT_MONO,
        rowheight=22,
        bordercolor=GREEN_DIM,
        relief="flat",
    )
    style.configure("Treeview.Heading",
        background=BG,
        foreground=GREEN_MID,
        font=("Courier", 9, "bold"),
        bordercolor=GREEN_DIM,
        relief="flat",
    )
    style.map("Treeview",
        background=[("selected", GREEN_SEL)],
        foreground=[("selected", GREEN_HI)],
    )
    style.map("Treeview.Heading",
        background=[("active", GREEN_SEL)],
        foreground=[("active", GREEN_HI)],
    )

    # ── TScrollbar ────────────────────────────────────────────────────────────
    style.configure("TScrollbar",
        background=BG_PANEL,
        troughcolor=BG,
        arrowcolor=GREEN_DIM,
        bordercolor=BG,
        relief="flat",
    )
    style.map("TScrollbar",
        background=[("active", GREEN_DIM)],
    )

    # ── TLabelframe ───────────────────────────────────────────────────────────
    style.configure("TLabelframe",
        background=BG,
        bordercolor=GREEN_DIM,
        relief="flat",
    )
    style.configure("TLabelframe.Label",
        background=BG,
        foreground=GREEN_MID,
        font=("Courier", 9, "bold"),
    )

    # ── TSeparator ────────────────────────────────────────────────────────────
    style.configure("TSeparator", background=GREEN_DIM)

    # ── TProgressbar ──────────────────────────────────────────────────────────
    style.configure("TProgressbar",
        background=GREEN_MID,
        troughcolor=BG_PANEL,
        bordercolor=GREEN_DIM,
        thickness=8,
    )
