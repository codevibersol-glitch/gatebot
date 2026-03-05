"""
gatebot/state.py
Shared application state - synchronized across all tabs
"""

import threading
import json
import logging
from pathlib import Path
from typing import Optional, Callable, List

logger = logging.getLogger("gatebot.state")

STATE_FILE = Path.home() / ".gatebot" / "state.json"


class AppState:
    """
    Singleton-like shared state for the entire application.
    All tabs reference the same instance.
    """
    
    _instance = None
    
    def __new__(cls):
        if cls._instance is None:
            cls._instance = super().__new__(cls)
            cls._instance._init()
        return cls._instance
    
    def _init(self):
        # Current pair (synchronized across all tabs)
        self._current_pair = "BTC/USDT"
        self._current_timeframe = "5m"
        
        # Open positions (persisted across restarts)
        self._positions = {}  # symbol -> position data
        
        # Callbacks for pair changes
        self._pair_callbacks: List[Callable] = []
        self._lock = threading.Lock()
        
        # Load persisted state
        self._load_state()
    
    # ──────────────────────────────────────────────────────────────────
    # PAIR MANAGEMENT
    # ──────────────────────────────────────────────────────────────────
    
    @property
    def current_pair(self) -> str:
        with self._lock:
            return self._current_pair
    
    @current_pair.setter
    def current_pair(self, pair: str):
        with self._lock:
            if self._current_pair != pair:
                self._current_pair = pair
                logger.info(f"Pair changed to: {pair}")
                self._notify_pair_change(pair)
                self._save_state()
    
    @property
    def current_timeframe(self) -> str:
        with self._lock:
            return self._current_timeframe
    
    @current_timeframe.setter
    def current_timeframe(self, tf: str):
        with self._lock:
            if self._current_timeframe != tf:
                self._current_timeframe = tf
                logger.info(f"Timeframe changed to: {tf}")
                self._save_state()
    
    def on_pair_change(self, callback: Callable):
        """Register a callback for pair changes."""
        self._pair_callbacks.append(callback)
    
    def _notify_pair_change(self, pair: str):
        """Notify all registered callbacks."""
        for cb in self._pair_callbacks:
            try:
                cb(pair)
            except Exception as e:
                logger.error(f"Pair change callback error: {e}")
    
    # ──────────────────────────────────────────────────────────────────
    # POSITION MANAGEMENT
    # ──────────────────────────────────────────────────────────────────
    
    def add_position(self, symbol: str, position_data: dict):
        """Add or update a position."""
        with self._lock:
            self._positions[symbol] = position_data
            logger.info(f"Position added: {symbol}")
            self._save_state()
    
    def remove_position(self, symbol: str):
        """Remove a position."""
        with self._lock:
            if symbol in self._positions:
                del self._positions[symbol]
                logger.info(f"Position removed: {symbol}")
                self._save_state()
    
    def get_position(self, symbol: str) -> Optional[dict]:
        """Get position data for a symbol."""
        with self._lock:
            return self._positions.get(symbol)
    
    def get_all_positions(self) -> dict:
        """Get all positions."""
        with self._lock:
            return self._positions.copy()
    
    def has_position(self, symbol: str) -> bool:
        """Check if position exists for symbol."""
        with self._lock:
            return symbol in self._positions
    
    def clear_all_positions(self):
        """Clear all positions."""
        with self._lock:
            self._positions.clear()
            self._save_state()
    
    # ──────────────────────────────────────────────────────────────────
    # PERSISTENCE
    # ──────────────────────────────────────────────────────────────────
    
    def _save_state(self):
        """Save state to disk."""
        try:
            state = {
                "current_pair": self._current_pair,
                "current_timeframe": self._current_timeframe,
                "positions": self._positions
            }
            STATE_FILE.parent.mkdir(exist_ok=True)
            STATE_FILE.write_text(json.dumps(state, indent=2))
        except Exception as e:
            logger.error(f"Save state error: {e}")
    
    def _load_state(self):
        """Load state from disk."""
        try:
            if STATE_FILE.exists():
                state = json.loads(STATE_FILE.read_text())
                self._current_pair = state.get("current_pair", "BTC/USDT")
                self._current_timeframe = state.get("current_timeframe", "5m")
                self._positions = state.get("positions", {})
                logger.info(f"State loaded: {len(self._positions)} positions")
        except Exception as e:
            logger.error(f"Load state error: {e}")
    
    def clear_state(self):
        """Clear all state (for testing)."""
        with self._lock:
            self._current_pair = "BTC/USDT"
            self._current_timeframe = "5m"
            self._positions.clear()
            self._save_state()


# Global singleton instance
app_state = AppState()
