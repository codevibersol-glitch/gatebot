"""
gatebot/stats/tracker.py
Comprehensive trading statistics tracker using Gate.io API trade history.
"""

import logging
from typing import Dict, List, Optional
from dataclasses import dataclass, field
from datetime import datetime

logger = logging.getLogger("gatebot.stats")


@dataclass
class TradeStats:
    """Statistics for a single symbol."""
    symbol: str
    total_buys: int = 0
    total_sells: int = 0
    total_buy_volume: float = 0.0
    total_sell_volume: float = 0.0
    total_spent: float = 0.0
    total_received: float = 0.0
    realized_pnl: float = 0.0
    current_qty: float = 0.0
    avg_buy_price: float = 0.0
    avg_sell_price: float = 0.0
    current_cost_basis: float = 0.0
    win_rate: float = 0.0
    profitable_trades: int = 0
    losing_trades: int = 0


@dataclass
class PortfolioStats:
    """Overall portfolio statistics."""
    total_invested: float = 0.0
    total_current_value: float = 0.0
    total_realized_pnl: float = 0.0
    total_unrealized_pnl: float = 0.0
    total_pnl: float = 0.0
    total_return_pct: float = 0.0
    win_rate: float = 0.0
    total_trades: int = 0
    profitable_trades: int = 0
    losing_trades: int = 0
    best_trade: float = 0.0
    worst_trade: float = 0.0
    avg_win: float = 0.0
    avg_loss: float = 0.0
    profit_factor: float = 0.0


class StatsTracker:
    """
    Tracks comprehensive trading statistics from Gate.io API.
    """
    
    def __init__(self, exchange):
        self.exchange = exchange
        self.symbol_stats: Dict[str, TradeStats] = {}
        self.portfolio_stats: Optional[PortfolioStats] = None
        self.last_update: Optional[datetime] = None
    
    def update_stats(self, symbols: List[str]) -> Dict[str, TradeStats]:
        """
        Update statistics for given symbols by fetching trade history.
        """
        for symbol in symbols:
            try:
                self._update_symbol_stats(symbol)
            except Exception as e:
                logger.error(f"Failed to update stats for {symbol}: {e}")
        
        self._calculate_portfolio_stats()
        self.last_update = datetime.now()
        
        return self.symbol_stats
    
    def _update_symbol_stats(self, symbol: str) -> TradeStats:
        """
        Calculate statistics for a single symbol using FIFO accounting.
        """
        # Fetch trade history
        trades = self.exchange.fetch_spot_trades(symbol, limit=100)
        
        if not trades:
            # Initialize empty stats
            self.symbol_stats[symbol] = TradeStats(symbol=symbol)
            return self.symbol_stats[symbol]
        
        # Initialize stats
        stats = TradeStats(symbol=symbol)
        
        # FIFO inventory: list of [qty, cost_per_unit]
        inventory = []
        total_spent = 0.0
        total_received = 0.0
        trade_pnls = []  # Track individual trade PnLs for win rate
        
        for trade in sorted(trades, key=lambda t: t.get('timestamp', 0)):
            side = trade.get('side', '').lower()
            qty = float(trade.get('amount', 0) or 0)
            price = float(trade.get('price', 0) or 0)
            
            if qty <= 0 or price <= 0:
                continue
            
            if side == 'buy':
                stats.total_buys += 1
                stats.total_buy_volume += qty
                cost = qty * price
                stats.total_spent += cost
                
                # Add to inventory
                inventory.append([qty, price])
                total_spent += cost
                
                logger.debug(f"[STATS] {symbol} BUY: +{qty} @ ${price}")
                
            elif side == 'sell':
                stats.total_sells += 1
                stats.total_sell_volume += qty
                revenue = qty * price
                stats.total_received += revenue
                total_received += revenue
                
                # Calculate realized PnL using FIFO
                remaining_to_sell = qty
                trade_cost = 0.0
                
                while remaining_to_sell > 0 and inventory:
                    oldest_lot = inventory[0]
                    if oldest_lot[0] <= remaining_to_sell:
                        # Use up entire lot
                        trade_cost += oldest_lot[0] * oldest_lot[1]
                        remaining_to_sell -= oldest_lot[0]
                        inventory.pop(0)
                    else:
                        # Partially use lot
                        used = remaining_to_sell
                        trade_cost += used * oldest_lot[1]
                        oldest_lot[0] -= used
                        remaining_to_sell = 0
                
                # Calculate PnL for this sell
                sell_pnl = revenue - trade_cost
                stats.realized_pnl += sell_pnl
                trade_pnls.append(sell_pnl)
                
                logger.debug(f"[STATS] {symbol} SELL: -{qty} @ ${price} | PnL: ${sell_pnl:.2f}")
        
        # Calculate remaining position stats
        remaining_qty = sum(lot[0] for lot in inventory)
        remaining_cost = sum(lot[0] * lot[1] for lot in inventory)
        
        stats.current_qty = remaining_qty
        stats.current_cost_basis = remaining_cost
        stats.avg_buy_price = stats.total_spent / stats.total_buy_volume if stats.total_buy_volume > 0 else 0
        stats.avg_sell_price = stats.total_received / stats.total_sell_volume if stats.total_sell_volume > 0 else 0
        
        # Calculate win rate
        if trade_pnls:
            profitable = [p for p in trade_pnls if p > 0]
            losing = [p for p in trade_pnls if p < 0]
            stats.profitable_trades = len(profitable)
            stats.losing_trades = len(losing)
            stats.win_rate = len(profitable) / len(trade_pnls) * 100 if trade_pnls else 0
        
        self.symbol_stats[symbol] = stats
        logger.info(
            f"[STATS] {symbol}: Buys={stats.total_buys}, Sells={stats.total_sells}, "
            f"Realized PnL=${stats.realized_pnl:.2f}, "
            f"Current Qty={stats.current_qty:.4f}, Cost Basis=${stats.current_cost_basis:.2f}"
        )
        
        return stats
    
    def _calculate_portfolio_stats(self) -> PortfolioStats:
        """
        Calculate overall portfolio statistics.
        """
        portfolio = PortfolioStats()
        
        total_cost_basis = 0.0
        all_pnls = []
        
        for symbol, stats in self.symbol_stats.items():
            # Get current price
            ticker = self.exchange.fetch_ticker(symbol)
            current_price = ticker.get('last', 0) if ticker else 0
            
            # Current value
            current_value = stats.current_qty * current_price
            portfolio.total_current_value += current_value
            
            # Total invested (cost basis)
            portfolio.total_invested += stats.current_cost_basis
            total_cost_basis += stats.current_cost_basis
            
            # Unrealized PnL
            unrealized_pnl = current_value - stats.current_cost_basis
            portfolio.total_unrealized_pnl += unrealized_pnl
            
            # Realized PnL
            portfolio.total_realized_pnl += stats.realized_pnl
            
            # Total trades
            portfolio.total_trades += stats.total_sells  # Count completed trades
            portfolio.profitable_trades += stats.profitable_trades
            portfolio.losing_trades += stats.losing_trades
            
            # Track individual PnLs for stats
            if stats.realized_pnl != 0:
                all_pnls.append(stats.realized_pnl)
            
            # Best/worst trades
            if stats.realized_pnl > portfolio.best_trade:
                portfolio.best_trade = stats.realized_pnl
            if stats.realized_pnl < portfolio.worst_trade:
                portfolio.worst_trade = stats.realized_pnl
        
        # Total PnL
        portfolio.total_pnl = portfolio.total_realized_pnl + portfolio.total_unrealized_pnl
        
        # Total return
        if portfolio.total_invested > 0:
            portfolio.total_return_pct = (portfolio.total_pnl / portfolio.total_invested) * 100
        
        # Win rate
        if portfolio.total_trades > 0:
            portfolio.win_rate = portfolio.profitable_trades / portfolio.total_trades * 100
        
        # Profit factor
        total_wins = sum(p for p in all_pnls if p > 0)
        total_losses = abs(sum(p for p in all_pnls if p < 0))
        if total_losses > 0:
            portfolio.profit_factor = total_wins / total_losses
        elif total_wins > 0:
            portfolio.profit_factor = float('inf')  # All wins, no losses
        
        # Average win/loss
        if portfolio.profitable_trades > 0:
            portfolio.avg_win = sum(p for p in all_pnls if p > 0) / portfolio.profitable_trades
        if portfolio.losing_trades > 0:
            portfolio.avg_loss = abs(sum(p for p in all_pnls if p < 0)) / portfolio.losing_trades
        
        self.portfolio_stats = portfolio
        return portfolio
    
    def get_stats_summary(self) -> str:
        """
        Get formatted summary of all statistics.
        """
        if not self.portfolio_stats:
            return "No stats available"
        
        p = self.portfolio_stats
        
        lines = [
            "=" * 60,
            "📊 PORTFOLIO STATISTICS",
            "=" * 60,
            f"💰 Total Invested: ${p.total_invested:.2f}",
            f"💵 Current Value: ${p.total_current_value:.2f}",
            f"📈 Total PnL: ${p.total_pnl:+.2f} ({p.total_return_pct:+.2f}%)",
            f"   ├─ Realized: ${p.total_realized_pnl:+.2f}",
            f"   └─ Unrealized: ${p.total_unrealized_pnl:+.2f}",
            "",
            f"📊 Trading Stats:",
            f"   Total Trades: {p.total_trades}",
            f"   Win Rate: {p.win_rate:.1f}%",
            f"   Profit Factor: {p.profit_factor:.2f}",
            f"   Avg Win: ${p.avg_win:.2f}",
            f"   Avg Loss: ${p.avg_loss:.2f}",
            "",
            f"🏆 Best Trade: ${p.best_trade:+.2f}",
            f"📉 Worst Trade: ${p.worst_trade:+.2f}",
            "=" * 60,
        ]
        
        # Add per-symbol stats
        for symbol, stats in self.symbol_stats.items():
            lines.extend([
                "",
                f"📊 {symbol}:",
                f"   Buys: {stats.total_buys} | Sells: {stats.total_sells}",
                f"   Avg Buy: ${stats.avg_buy_price:.4f} | Avg Sell: ${stats.avg_sell_price:.4f}",
                f"   Realized PnL: ${stats.realized_pnl:+.2f}",
                f"   Current: {stats.current_qty:.4f} @ ${stats.current_cost_basis:.2f}",
            ])
        
        return "\n".join(lines)
