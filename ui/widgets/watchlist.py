"""
gatebot/ui/widgets/watchlist.py
Multi-pair live watchlist widget.
Displays a grid of ticker cards (symbol, price, 24h %) for up to 20 pairs.
Refreshes from exchange.fetch_tickers() every WATCHLIST_REFRESH seconds via
the gui_queue pattern — no direct widget access from background threads.
"""

import tkinter as tk
from tkinter import ttk

from gatebot.config import (
    BG_MID, BG_PANEL, BG_HOVER, FG_MAIN, FG_DIM, FG_BRIGHT,
    ACCENT, GREEN, RED, TEAL,
    WATCHLIST_DEFAULT,
    FONT_MONO, FONT_BOLD,
)


class WatchlistWidget(ttk.Frame):
    """
    Grid of TickerCards, one per pair.
    Call update_ticker(symbol, ticker_dict) from the main thread to refresh.
    """

    COLS = 4   # cards per row

    def __init__(self, parent, on_pair_selected=None, **kwargs):
        super().__init__(parent, **kwargs)
        self.configure(style="TFrame")
        self._on_pair_selected = on_pair_selected  # callback(symbol)
        self._cards: dict = {}                     # symbol → TickerCard
        self._pairs: list = list(WATCHLIST_DEFAULT)
        self._build_header()
        self._build_grid()

    # ── Construction ──────────────────────────────────────────────────────────

    def _build_header(self) -> None:
        hdr = ttk.Frame(self, style="Panel.TFrame")
        hdr.pack(fill=tk.X, side=tk.TOP)
        ttk.Label(hdr, text=" WATCHLIST", style="Header.TLabel").pack(
            side=tk.LEFT, padx=12, pady=8)
        ttk.Label(hdr, text="click a pair to open chart →",
                  style="Dim.TLabel").pack(side=tk.LEFT)

    def _build_grid(self) -> None:
        self._grid_frame = ttk.Frame(self, style="TFrame")
        self._grid_frame.pack(fill=tk.BOTH, expand=True, padx=8, pady=4)
        for i, symbol in enumerate(self._pairs):
            card = TickerCard(
                self._grid_frame, symbol,
                on_click=self._on_pair_selected,
            )
            row, col = divmod(i, self.COLS)
            card.grid(row=row, column=col, padx=4, pady=4, sticky=tk.NSEW)
            self._grid_frame.columnconfigure(col, weight=1)
            self._cards[symbol] = card

    # ── Public API ────────────────────────────────────────────────────────────

    def update_ticker(self, symbol: str, ticker: dict) -> None:
        """Update a single card. Must be called from the main thread."""
        if symbol in self._cards:
            self._cards[symbol].refresh(ticker)

    def update_all(self, tickers: dict) -> None:
        """Bulk update from exchange.fetch_tickers() result."""
        for sym, t in tickers.items():
            if sym in self._cards:
                self._cards[sym].refresh(t)

    def set_pairs(self, pairs: list) -> None:
        """Rebuild grid with a new list of pairs."""
        for w in self._grid_frame.winfo_children():
            w.destroy()
        self._cards.clear()
        self._pairs = list(pairs)
        for i, symbol in enumerate(self._pairs):
            card = TickerCard(self._grid_frame, symbol,
                              on_click=self._on_pair_selected)
            row, col = divmod(i, self.COLS)
            card.grid(row=row, column=col, padx=4, pady=4, sticky=tk.NSEW)
            self._grid_frame.columnconfigure(col, weight=1)
            self._cards[symbol] = card

    def highlight(self, symbol: str) -> None:
        """Visually mark the active/selected pair."""
        for sym, card in self._cards.items():
            card.set_active(sym == symbol)


class TickerCard(tk.Frame):
    """
    Single pair ticker card — a coloured panel showing:
      Symbol  |  Last price  |  24h change %  |  volume
    Flashes green/red briefly when price changes.
    """

    def __init__(self, parent, symbol: str, on_click=None, **kwargs):
        super().__init__(
            parent,
            bg=BG_MID,
            relief="flat",
            cursor="hand2",
            padx=12, pady=10,
            **kwargs,
        )
        self._symbol   = symbol
        self._on_click = on_click
        self._last_price: float = 0.0
        self._active = False

        self._build()
        self.bind("<Button-1>", self._click)
        for child in self.winfo_children():
            child.bind("<Button-1>", self._click)

    def _build(self) -> None:
        # Symbol label (top-left)
        self._sym_lbl = tk.Label(
            self, text=self._symbol,
            bg=BG_MID, fg=ACCENT,
            font=FONT_BOLD, anchor="w",
        )
        self._sym_lbl.grid(row=0, column=0, columnspan=2, sticky=tk.W)

        # Price (large, bottom-left)
        self._price_lbl = tk.Label(
            self, text="—",
            bg=BG_MID, fg=FG_BRIGHT,
            font=("Consolas", 13, "bold"),
        )
        self._price_lbl.grid(row=1, column=0, sticky=tk.W, pady=(4, 0))

        # Change % (top-right)
        self._chg_lbl = tk.Label(
            self, text="—%",
            bg=BG_MID, fg=FG_DIM,
            font=("Consolas", 10, "bold"),
        )
        self._chg_lbl.grid(row=0, column=1, sticky=tk.E)

        # Volume (bottom-right)
        self._vol_lbl = tk.Label(
            self, text="vol —",
            bg=BG_MID, fg=FG_DIM,
            font=("Consolas", 8),
        )
        self._vol_lbl.grid(row=1, column=1, sticky=tk.E, pady=(4, 0))

        self.columnconfigure(0, weight=1)
        self.columnconfigure(1, weight=1)

    def refresh(self, ticker: dict) -> None:
        last    = ticker.get("last")   or 0.0
        change  = ticker.get("percentage") or 0.0
        volume  = ticker.get("baseVolume") or 0.0

        # Format price
        if last >= 1000:
            price_str = f"{last:,.2f}"
        elif last >= 1:
            price_str = f"{last:,.4f}"
        else:
            price_str = f"{last:.6f}"

        # Colour based on direction vs last price
        if last > self._last_price and self._last_price > 0:
            flash_col = GREEN
        elif last < self._last_price and self._last_price > 0:
            flash_col = RED
        else:
            flash_col = FG_BRIGHT
        self._last_price = last

        chg_col = GREEN if change >= 0 else RED
        chg_str = f"{change:+.2f}%"

        vol_str = (f"{volume/1e6:.1f}M" if volume >= 1e6
                   else f"{volume/1e3:.0f}K" if volume >= 1e3
                   else f"{volume:.0f}")

        self._price_lbl.config(text=price_str, fg=flash_col)
        self._chg_lbl.config(text=chg_str,   fg=chg_col)
        self._vol_lbl.config(text=f"vol {vol_str}")

        # Flash & fade back after 600ms
        self.after(600, lambda: self._price_lbl.config(fg=FG_BRIGHT))

    def set_active(self, active: bool) -> None:
        self._active = active
        bg = BG_PANEL if active else BG_MID
        self.config(bg=bg)
        for w in self.winfo_children():
            try:
                w.config(bg=bg)
            except Exception:
                pass

    def _click(self, _event=None) -> None:
        if self._on_click:
            self._on_click(self._symbol)
