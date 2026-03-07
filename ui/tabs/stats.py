"""
gatebot/ui/tabs/stats.py
Statistics tab — comprehensive portfolio analytics and trade history.
"""

import tkinter as tk
from tkinter import ttk
import logging
from datetime import datetime

logger = logging.getLogger("gatebot.ui.stats")


class StatsTab:
    """Statistics and analytics tab."""
    
    def __init__(self, parent: ttk.Notebook, exchange, gui_queue):
        self.exchange = exchange
        self.gui_queue = gui_queue
        self.stats_tracker = None
        self.frame = ttk.Frame(parent)
        
        self._setup_ui()
        self._start_stats_loop()
    
    def _setup_ui(self):
        """Setup the statistics tab UI."""
        # Main container with scrollbar
        main_frame = ttk.Frame(self.frame)
        main_frame.pack(fill=tk.BOTH, expand=True, padx=10, pady=10)
        
        canvas = tk.Canvas(main_frame, bg="#1e1e2e", highlightthickness=0)
        scrollbar = ttk.Scrollbar(main_frame, orient="vertical", command=canvas.yview)
        
        self.stats_frame = ttk.Frame(canvas)
        
        canvas_window = canvas.create_window((0, 0), window=self.stats_frame, anchor="nw")
        
        canvas.configure(yscrollcommand=scrollbar.set)
        
        scrollbar.pack(side="right", fill="y")
        canvas.pack(side="left", fill="both", expand=True)
        
        def _configure_canvas(event):
            canvas.configure(scrollregion=canvas.bbox("all"))
            canvas.itemconfig(canvas_window, width=event.width)
        
        canvas.bind("<Configure>", _configure_canvas)
        
        # Stats update button
        btn_frame = ttk.Frame(self.stats_frame)
        btn_frame.pack(fill="x", pady=(0, 10))
        
        refresh_btn = ttk.Button(
            btn_frame,
            text="🔄 Refresh Stats",
            command=self._refresh_stats
        )
        refresh_btn.pack(side="left")
        
        self.last_update_label = ttk.Label(
            btn_frame,
            text="Last update: --:--:--",
            foreground="#6c7086"
        )
        self.last_update_label.pack(side="right", padx=10)
        
        # Portfolio summary section
        self._create_portfolio_summary()
        
        # Symbol stats section
        self._create_symbol_stats()
        
        # Trade history section
        self._create_trade_history()
    
    def _create_portfolio_summary(self):
        """Create portfolio summary card."""
        frame = ttk.LabelFrame(self.stats_frame, text=" 📊 Portfolio Summary ", padding=10)
        frame.pack(fill="x", pady=5)
        
        self.portfolio_labels = {}
        
        metrics = [
            ("total_invested", "💰 Total Invested", "$0.00"),
            ("current_value", "💵 Current Value", "$0.00"),
            ("total_pnl", "📈 Total PnL", "$0.00 (0.00%)"),
            ("realized_pnl", "├─ Realized PnL", "$0.00"),
            ("unrealized_pnl", "└─ Unrealized PnL", "$0.00"),
            ("win_rate", "🎯 Win Rate", "0.0%"),
            ("total_trades", "📊 Total Trades", "0"),
            ("profit_factor", "📊 Profit Factor", "0.00"),
        ]
        
        for key, label, default in metrics:
            row_frame = ttk.Frame(frame)
            row_frame.pack(fill="x", pady=2)
            
            ttk.Label(row_frame, text=label, width=20, anchor="w").pack(side="left")
            value_label = ttk.Label(
                row_frame,
                text=default,
                font=("Consolas", 11, "bold")
            )
            value_label.pack(side="left", fill="x", expand=True)
            
            self.portfolio_labels[key] = value_label
    
    def _create_symbol_stats(self):
        """Create per-symbol statistics section."""
        frame = ttk.LabelFrame(self.stats_frame, text=" 📈 Symbol Statistics ", padding=10)
        frame.pack(fill="both", expand=True, pady=5)
        
        self.symbol_stats_frame = ttk.Frame(frame)
        self.symbol_stats_frame.pack(fill="x")
    
    def _create_trade_history(self):
        """Create trade history section."""
        frame = ttk.LabelFrame(self.stats_frame, text=" 📜 Recent Trades ", padding=10)
        frame.pack(fill="both", expand=True, pady=5)
        
        # Treeview for trades
        columns = ("time", "symbol", "side", "price", "amount", "value", "pnl")
        
        self.trade_tree = ttk.Treeview(frame, columns=columns, show="headings", height=10)
        
        for col in columns:
            self.trade_tree.heading(col, text=col.title())
            self.trade_tree.column(col, width=100, anchor="center")
        
        self.trade_tree.column("symbol", width=120, anchor="w")
        self.trade_tree.column("side", width=60)
        self.trade_tree.column("time", width=140)
        
        scrollbar = ttk.Scrollbar(frame, orient="vertical", command=self.trade_tree.yview)
        self.trade_tree.configure(yscrollcommand=scrollbar.set)
        
        self.trade_tree.pack(side="left", fill="both", expand=True)
        scrollbar.pack(side="right", fill="y")
    
    def _start_stats_loop(self):
        """Start periodic stats update."""
        self._refresh_stats()
    
    def _refresh_stats(self):
        """Refresh all statistics."""
        try:
            # Import stats tracker
            from gatebot.stats.tracker import StatsTracker
            
            # Initialize if needed
            if self.stats_tracker is None:
                self.stats_tracker = StatsTracker(self.exchange)
            
            # Get symbols from positions (limit for performance)
            symbols = list(self.exchange.get_markets())[:20]
            
            # Update stats
            self.stats_tracker.update_stats(symbols)
            
            # Update UI
            self._update_portfolio_display()
            self._update_symbol_display()
            
            # Update timestamp
            now = datetime.now().strftime("%H:%M:%S")
            self.last_update_label.config(text=f"Last update: {now}")
            
        except Exception as e:
            logger.error(f"Stats refresh error: {e}")
    
    def _update_portfolio_display(self):
        """Update portfolio summary display."""
        if not self.stats_tracker or not self.stats_tracker.portfolio_stats:
            return
        
        p = self.stats_tracker.portfolio_stats
        
        # Update labels
        self.portfolio_labels["total_invested"].config(text=f"${p.total_invested:.2f}")
        self.portfolio_labels["current_value"].config(text=f"${p.total_current_value:.2f}")
        
        pnl_text = f"${p.total_pnl:+.2f} ({p.total_return_pct:+.2f}%)"
        pnl_color = "#a6e3a1" if p.total_pnl >= 0 else "#f38ba8"
        self.portfolio_labels["total_pnl"].config(text=pnl_text, foreground=pnl_color)
        
        realized_color = "#a6e3a1" if p.total_realized_pnl >= 0 else "#f38ba8"
        self.portfolio_labels["realized_pnl"].config(
            text=f"${p.total_realized_pnl:+.2f}",
            foreground=realized_color
        )
        
        unrealized_color = "#a6e3a1" if p.total_unrealized_pnl >= 0 else "#f38ba8"
        self.portfolio_labels["unrealized_pnl"].config(
            text=f"${p.total_unrealized_pnl:+.2f}",
            foreground=unrealized_color
        )
        
        self.portfolio_labels["win_rate"].config(text=f"{p.win_rate:.1f}%")
        self.portfolio_labels["total_trades"].config(text=str(p.total_trades))
        
        pf_value = f"{p.profit_factor:.2f}" if p.profit_factor != float('inf') else "∞"
        self.portfolio_labels["profit_factor"].config(text=pf_value)
    
    def _update_symbol_display(self):
        """Update per-symbol statistics."""
        # Clear existing
        for widget in self.symbol_stats_frame.winfo_children():
            widget.destroy()
        
        if not self.stats_tracker:
            return
        
        for symbol, stats in self.stats_tracker.symbol_stats.items():
            frame = ttk.LabelFrame(self.symbol_stats_frame, text=f" {symbol} ", padding=5)
            frame.pack(fill="x", pady=3)
            
            info_text = (
                f"Buys: {stats.total_buys} | Sells: {stats.total_sells} | "
                f"Realized: ${stats.realized_pnl:+.2f} | "
                f"Current: {stats.current_qty:.4f} (${stats.current_cost_basis:.2f})"
            )
            
            ttk.Label(frame, text=info_text).pack(anchor="w")
