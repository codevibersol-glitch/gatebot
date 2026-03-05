"""
gatebot/trading/backtest.py
Advanced backtesting engine with equity curve, Sharpe, drawdown, profit factor.
"""

from __future__ import annotations
import logging
from dataclasses import dataclass, field

import pandas as pd

from gatebot.trading.strategies import BaseStrategy
from gatebot import indicators as ind

logger = logging.getLogger("gatebot.backtest")

SLIPPAGE = 0.001   # 0.1% market order slippage (each side)
TAKER_FEE = 0.0006  # Gate.io taker fee


@dataclass
class TradeRecord:
    entry_time:  str
    exit_time:   str
    side:        str
    entry_price: float
    exit_price:  float
    qty:         float
    pnl_pct:     float
    pnl_usd:     float


@dataclass
class BacktestResult:
    trades:       list[TradeRecord] = field(default_factory=list)
    equity_curve: pd.Series         = field(default_factory=pd.Series)
    initial_capital: float          = 1000.0
    final_capital:   float          = 1000.0
    pnl_pct:      float             = 0.0
    win_rate:     float             = 0.0
    trade_count:  int               = 0
    sharpe:       float             = 0.0
    max_drawdown: float             = 0.0
    profit_factor: float            = 0.0


class BacktestEngine:
    """
    Bar-by-bar simulation.
    Simulates ONE position at a time per call (same as live bot behavior).
    """

    def run(
        self,
        df: pd.DataFrame,
        strategy: BaseStrategy,
        initial_capital: float = 1000.0,
        position_size_pct: float = 10.0,
        stop_loss_pct: float = 2.0,
        take_profit_pct: float = 5.0,
        trailing_stop: bool = False,
        trailing_pct: float = 1.5,
        use_atr_stop: bool = False,
    ) -> BacktestResult:

        if df.empty or len(df) < 60:
            return BacktestResult(initial_capital=initial_capital,
                                  final_capital=initial_capital)

        capital    = initial_capital
        trades:    list[TradeRecord] = []
        equity:    list[float]       = [capital]
        equity_idx: list             = [df.index[0]]

        in_position = False
        entry_price = 0.0
        entry_qty   = 0.0
        entry_side  = ""
        entry_time  = None
        peak_price  = 0.0
        atr_stop_val = None

        for i in range(50, len(df)):
            window = df.iloc[:i]
            bar    = df.iloc[i]
            price  = float(bar["close"])

            if in_position:
                sign  = 1 if entry_side == "buy" else -1
                pnl   = sign * (price - entry_price) / entry_price * 100.0

                # Update trailing peak
                if entry_side == "buy":
                    peak_price = max(peak_price, price)
                else:
                    peak_price = min(peak_price, price)

                # Stop-loss
                sl = (atr_stop_val * 2 / entry_price * 100.0
                      if use_atr_stop and atr_stop_val else stop_loss_pct)

                exit_reason = None
                if pnl <= -sl:
                    exit_reason = "SL"
                elif pnl >= take_profit_pct:
                    exit_reason = "TP"
                elif trailing_stop:
                    peak_pnl = sign * (peak_price - entry_price) / entry_price * 100.0
                    drawdown  = peak_pnl - pnl
                    if drawdown >= trailing_pct:
                        exit_reason = "TS"

                if exit_reason:
                    # Apply slippage & fee on exit
                    exit_p  = price * (1 - SLIPPAGE) if entry_side == "buy" else price * (1 + SLIPPAGE)
                    fee_usd = entry_qty * exit_p * TAKER_FEE
                    raw_pnl = sign * (exit_p - entry_price) * entry_qty
                    net_pnl = raw_pnl - fee_usd
                    pnl_pct = net_pnl / (entry_price * entry_qty) * 100.0
                    capital += net_pnl

                    trades.append(TradeRecord(
                        entry_time  = str(entry_time),
                        exit_time   = str(df.index[i]),
                        side        = entry_side,
                        entry_price = entry_price,
                        exit_price  = exit_p,
                        qty         = entry_qty,
                        pnl_pct     = pnl_pct,
                        pnl_usd     = net_pnl,
                    ))
                    equity.append(capital)
                    equity_idx.append(df.index[i])
                    in_position = False

            else:
                sig = strategy.signal(window)
                action = sig.get("action")
                if action not in ("buy", "sell"):
                    continue

                # Entry sizing
                notional    = capital * (position_size_pct / 100.0)
                entry_slip  = price * (1 + SLIPPAGE) if action == "buy" else price * (1 - SLIPPAGE)
                fee_usd     = notional * TAKER_FEE
                entry_qty   = (notional - fee_usd) / entry_slip
                entry_price = entry_slip
                entry_side  = action
                entry_time  = df.index[i]
                peak_price  = entry_price
                atr_stop_val = sig.get("atr_stop")
                in_position = True

        # Force-close any open position at end
        if in_position and len(df) > 0:
            exit_p  = float(df["close"].iloc[-1])
            sign    = 1 if entry_side == "buy" else -1
            fee_usd = entry_qty * exit_p * TAKER_FEE
            raw_pnl = sign * (exit_p - entry_price) * entry_qty
            net_pnl = raw_pnl - fee_usd
            pnl_pct = net_pnl / (entry_price * entry_qty) * 100.0
            capital += net_pnl
            trades.append(TradeRecord(
                entry_time  = str(entry_time),
                exit_time   = str(df.index[-1]) + " [forced]",
                side        = entry_side,
                entry_price = entry_price,
                exit_price  = exit_p,
                qty         = entry_qty,
                pnl_pct     = pnl_pct,
                pnl_usd     = net_pnl,
            ))
            equity.append(capital)
            equity_idx.append(df.index[-1])

        # Build equity curve Series
        eq_series  = pd.Series(equity, index=equity_idx)
        returns    = eq_series.pct_change().dropna()
        pnl_series = pd.Series([t.pnl_usd for t in trades])

        total_pnl_pct = (capital - initial_capital) / initial_capital * 100.0
        win_rate      = ind.win_rate(pnl_series) * 100.0 if trades else 0.0
        sharpe        = ind.sharpe_ratio(returns) if len(returns) > 1 else 0.0
        drawdown      = ind.max_drawdown(eq_series) * 100.0
        pf            = ind.profit_factor(pnl_series) if trades else 0.0

        return BacktestResult(
            trades        = trades,
            equity_curve  = eq_series,
            initial_capital = initial_capital,
            final_capital = capital,
            pnl_pct       = total_pnl_pct,
            win_rate      = win_rate,
            trade_count   = len(trades),
            sharpe        = sharpe,
            max_drawdown  = drawdown,
            profit_factor = pf,
        )
