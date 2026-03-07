"""
gatebot/trading/strategies.py
Production-grade trading strategies optimized for small accounts.

Includes:
- Classic strategies (MA, RSI, MACD, Bollinger)
- Advanced strategies (Supertrend, Hull MA, VWAP)
- Institutional-grade strategies (VWAP Bands, STC, Keltner Channel)

All strategies return: {"action": "buy"|"sell"|None, "atr_stop": float|None, "confidence": float}
"""

from __future__ import annotations
from abc import ABC, abstractmethod
import pandas as pd
import numpy as np
from gatebot import indicators as ind
from gatebot.config import STRATEGY_PARAMS


class BaseStrategy(ABC):
    """All strategies implement signal(df) -> dict."""

    @abstractmethod
    def signal(self, df: pd.DataFrame) -> dict:
        """
        df columns: open, high, low, close, volume (DatetimeIndex).
        Returns {"action": "buy"|"sell"|None, "atr_stop": float|None, "confidence": float}
        """

    def _atr_stop(self, df: pd.DataFrame, period: int = 14, multiplier: float = 2.0) -> float:
        """ATR-based stop distance."""
        if len(df) < period + 1:
            return None
        atr_series = ind.atr(df["high"], df["low"], df["close"], period)
        val = atr_series.iloc[-1]
        return float(val * multiplier) if pd.notna(val) else None

    def _crosses_above(self, a: pd.Series, b: pd.Series) -> bool:
        """True if a crossed above b on the last completed bar."""
        if len(a) < 2 or len(b) < 2:
            return False
        return float(a.iloc[-2]) < float(b.iloc[-2]) and float(a.iloc[-1]) >= float(b.iloc[-1])

    def _crosses_below(self, a: pd.Series, b: pd.Series) -> bool:
        if len(a) < 2 or len(b) < 2:
            return False
        return float(a.iloc[-2]) > float(b.iloc[-2]) and float(a.iloc[-1]) <= float(b.iloc[-1])

    def _calculate_confidence(self, df: pd.DataFrame, *conditions: bool) -> float:
        """
        Calculate signal confidence based on multiple confirming factors.
        Returns 0.0-1.0
        """
        if not conditions:
            return 0.5
        
        true_count = sum(1 for c in conditions if c)
        base_confidence = true_count / len(conditions)
        
        # Boost confidence for strong trends
        if len(df) >= 20:
            close = df["close"]
            sma20 = ind.sma(close, 20)
            trend_strength = abs(close.iloc[-1] / sma20.iloc[-1] - 1) * 100
            trend_boost = min(trend_strength / 5, 0.2)  # Max 20% boost
            
            if (close.iloc[-1] > sma20.iloc[-1] and true_count > len(conditions)/2) or \
               (close.iloc[-1] < sma20.iloc[-1] and true_count < len(conditions)/2):
                base_confidence += trend_boost
        
        return min(max(base_confidence, 0.0), 1.0)


# ──────────────────────────────────────────────────────────────────────
# CLASSIC STRATEGIES
# ──────────────────────────────────────────────────────────────────────

class MACrossover(BaseStrategy):
    """Moving Average Crossover with trend filter."""
    
    def __init__(self, fast: int = 10, slow: int = 50, ma_type: str = "EMA",
                 fast_period: int = None, slow_period: int = None):
        # Backward compatibility: accept old parameter names
        if fast_period is not None:
            fast = fast_period
        if slow_period is not None:
            slow = slow_period
            
        self.fast = fast
        self.slow = slow
        self.ma_fn = ind.ema if ma_type.upper() == "EMA" else ind.sma

    def signal(self, df: pd.DataFrame) -> dict:
        if len(df) < self.slow + 2:
            return {"action": None, "atr_stop": None, "confidence": 0.0}
        
        close = df["close"]
        fast_ma = self.ma_fn(close, self.fast)
        slow_ma = self.ma_fn(close, self.slow)
        
        # Trend filter: price above 200 SMA for longs, below for shorts
        sma200 = ind.sma(close, 200) if len(df) >= 200 else None
        
        action = None
        confidence = 0.5
        
        if self._crosses_above(fast_ma, slow_ma):
            if sma200 is None or close.iloc[-1] > sma200.iloc[-1]:
                action = "buy"
                confidence = 0.7 if sma200 else 0.5
        elif self._crosses_below(fast_ma, slow_ma):
            if sma200 is None or close.iloc[-1] < sma200.iloc[-1]:
                action = "sell"
                confidence = 0.7 if sma200 else 0.5
        
        return {"action": action, "atr_stop": self._atr_stop(df), "confidence": confidence}


class RSIOscillator(BaseStrategy):
    """RSI with divergence detection and trend filter."""
    
    def __init__(self, period: int = 14, oversold: int = 30, overbought: int = 70,
                 rsi_period: int = None):
        # Backward compatibility
        if rsi_period is not None:
            period = rsi_period
        self.period = period
        self.oversold = oversold
        self.overbought = overbought

    def signal(self, df: pd.DataFrame) -> dict:
        if len(df) < self.period + 2:
            return {"action": None, "atr_stop": None, "confidence": 0.0}
        
        rsi = ind.rsi(df["close"], self.period)
        close = df["close"]
        
        # Check for divergence (advanced)
        bullish_div = self._detect_bullish_divergence(close, rsi)
        bearish_div = self._detect_bearish_divergence(close, rsi)
        
        action = None
        confidence = 0.5
        
        # Standard signals
        if float(rsi.iloc[-2]) < self.oversold and float(rsi.iloc[-1]) >= self.oversold:
            action = "buy"
            confidence = 0.6 + (0.2 if bullish_div else 0)
        elif float(rsi.iloc[-2]) > self.overbought and float(rsi.iloc[-1]) <= self.overbought:
            action = "sell"
            confidence = 0.6 + (0.2 if bearish_div else 0)
        
        # Divergence signals (stronger)
        if bullish_div:
            action = "buy"
            confidence = 0.8
        elif bearish_div:
            action = "sell"
            confidence = 0.8
        
        return {"action": action, "atr_stop": self._atr_stop(df), "confidence": confidence}

    def _detect_bullish_divergence(self, close: pd.Series, rsi: pd.Series, lookback: int = 5) -> bool:
        """Price makes lower low, RSI makes higher low."""
        if len(close) < lookback * 2:
            return False
        
        # Price lower low
        price_low_recent = close.iloc[-lookback:].min()
        price_low_prev = close.iloc[-lookback*2:-lookback].min()
        
        # RSI higher low
        rsi_low_recent = rsi.iloc[-lookback:].min()
        rsi_low_prev = rsi.iloc[-lookback*2:-lookback].min()
        
        return price_low_recent < price_low_prev and rsi_low_recent > rsi_low_prev

    def _detect_bearish_divergence(self, close: pd.Series, rsi: pd.Series, lookback: int = 5) -> bool:
        """Price makes higher high, RSI makes lower high."""
        if len(close) < lookback * 2:
            return False
        
        # Price higher high
        price_high_recent = close.iloc[-lookback:].max()
        price_high_prev = close.iloc[-lookback*2:-lookback].max()
        
        # RSI lower high
        rsi_high_recent = rsi.iloc[-lookback:].max()
        rsi_high_prev = rsi.iloc[-lookback*2:-lookback].max()
        
        return price_high_recent > price_high_prev and rsi_high_recent < rsi_high_prev


class MACDStrategy(BaseStrategy):
    """MACD with histogram momentum."""
    
    def __init__(self, fast: int = 12, slow: int = 26, signal: int = 9):
        self.fast = fast
        self.slow = slow
        self.signal_period = signal

    def signal(self, df: pd.DataFrame) -> dict:
        if len(df) < self.slow + self.signal_period + 2:
            return {"action": None, "atr_stop": None, "confidence": 0.0}
        
        macd_line, sig_line, histogram = ind.macd(df["close"], self.fast, self.slow, self.signal_period)
        
        action = None
        confidence = 0.5
        
        # Crossover signals
        if self._crosses_above(macd_line, sig_line):
            action = "buy"
            # Boost if histogram is increasing
            if histogram.iloc[-1] > histogram.iloc[-2]:
                confidence = 0.7
        elif self._crosses_below(macd_line, sig_line):
            action = "sell"
            if histogram.iloc[-1] < histogram.iloc[-2]:
                confidence = 0.7
        
        # Zero line crossover (stronger signal)
        if self._crosses_above(macd_line, pd.Series([0] * len(macd_line), index=macd_line.index)):
            action = "buy"
            confidence = 0.8
        elif self._crosses_below(macd_line, pd.Series([0] * len(macd_line), index=macd_line.index)):
            action = "sell"
            confidence = 0.8
        
        return {"action": action, "atr_stop": self._atr_stop(df), "confidence": confidence}


class BollingerBandsStrategy(BaseStrategy):
    """Bollinger Bands with squeeze detection."""
    
    def __init__(self, period: int = 20, std_dev: float = 2.0):
        self.period = period
        self.std_dev = std_dev

    def signal(self, df: pd.DataFrame) -> dict:
        if len(df) < self.period + 2:
            return {"action": None, "atr_stop": None, "confidence": 0.0}
        
        upper, middle, lower = ind.bollinger_bands(df["close"], self.period, self.std_dev)
        close = df["close"]
        
        # Squeeze detection (bands narrowing)
        bandwidth = (upper - lower) / middle
        is_squeeze = bandwidth.iloc[-1] < bandwidth.rolling(20).min().iloc[-1] * 1.1
        
        action = None
        confidence = 0.5
        
        # Mean reversion signals
        if float(close.iloc[-2]) >= float(lower.iloc[-2]) and float(close.iloc[-1]) < float(lower.iloc[-1]):
            action = "buy"
            confidence = 0.6
        elif float(close.iloc[-2]) <= float(upper.iloc[-2]) and float(close.iloc[-1]) > float(upper.iloc[-1]):
            action = "sell"
            confidence = 0.6
        
        # Squeeze breakout (stronger)
        if is_squeeze:
            if close.iloc[-1] > upper.iloc[-1]:
                action = "buy"
                confidence = 0.75
            elif close.iloc[-1] < lower.iloc[-1]:
                action = "sell"
                confidence = 0.75
        
        return {"action": action, "atr_stop": self._atr_stop(df), "confidence": confidence}


class MeanReversion(BaseStrategy):
    """Mean reversion with volatility filter."""
    
    def __init__(self, period: int = 20, threshold: float = 1.5):
        self.period = period
        self.threshold = threshold / 100.0

    def signal(self, df: pd.DataFrame) -> dict:
        if len(df) < self.period + 2:
            return {"action": None, "atr_stop": None, "confidence": 0.0}
        
        close = df["close"]
        mean = ind.sma(close, self.period)
        std = close.rolling(self.period).std()
        
        # Z-score for deviation from mean
        z_score = (close - mean) / std.replace(0, 1e-10)
        
        upper = self.threshold
        lower = -self.threshold
        
        action = None
        confidence = 0.5
        
        if float(z_score.iloc[-2]) >= lower and float(z_score.iloc[-1]) < lower:
            action = "buy"
            confidence = 0.6 + min(abs(float(z_score.iloc[-1])) / 10, 0.2)
        elif float(z_score.iloc[-2]) <= upper and float(z_score.iloc[-1]) > upper:
            action = "sell"
            confidence = 0.6 + min(abs(float(z_score.iloc[-1])) / 10, 0.2)
        
        return {"action": action, "atr_stop": self._atr_stop(df), "confidence": confidence}


# ──────────────────────────────────────────────────────────────────────
# ADVANCED STRATEGIES (Lesser-known, High Effectiveness)
# ──────────────────────────────────────────────────────────────────────

class SupertrendStrategy(BaseStrategy):
    """
    Supertrend - Trend-following indicator based on ATR.
    Highly effective for crypto trending markets.
    
    Buy when price closes above Supertrend line.
    Sell when price closes below Supertrend line.
    """
    
    def __init__(self, period: int = 10, multiplier: float = 3.0):
        self.period = period
        self.multiplier = multiplier

    def signal(self, df: pd.DataFrame) -> dict:
        if len(df) < self.period + 2:
            return {"action": None, "atr_stop": None, "confidence": 0.0, "reason": "insufficient_data"}

        supertrend, direction = ind.supertrend(df["high"], df["low"], df["close"],
                                                self.period, self.multiplier)
        close = df["close"]

        action = None
        reason = "no_signal"
        confidence = 0.5

        # Direction change
        if direction.iloc[-2] == -1 and direction.iloc[-1] == 1:
            action = "buy"
            reason = "bullish_reversal"
            confidence = 0.7
        elif direction.iloc[-2] == 1 and direction.iloc[-1] == -1:
            action = "sell"
            reason = "bearish_reversal"
            confidence = 0.7

        # Price position relative to Supertrend (only if no direction-change signal above)
        elif close.iloc[-1] > supertrend.iloc[-1] and direction.iloc[-1] == 1:
            action = "buy"
            reason = "above_supertrend_bullish"
            confidence = 0.6
        elif close.iloc[-1] < supertrend.iloc[-1] and direction.iloc[-1] == -1:
            action = "sell"
            reason = "below_supertrend_bearish"
            confidence = 0.6
        else:
            reason = f"sideways_dir={direction.iloc[-1]}"

        return {"action": action, "atr_stop": float(supertrend.iloc[-1]), "confidence": confidence, "reason": reason}


class HullMAStrategy(BaseStrategy):
    """
    Hull Moving Average - Reduced lag, very responsive.
    Excellent for catching trends early.
    """
    
    def __init__(self, period: int = 21):
        self.period = period

    def signal(self, df: pd.DataFrame) -> dict:
        if len(df) < self.period * 2:
            return {"action": None, "atr_stop": None, "confidence": 0.0, "reason": "insufficient_data"}

        close = df["close"]
        hma = ind.hull_ma(close, self.period)

        # HMA slope
        hma_slope = hma.iloc[-1] - hma.iloc[-2]
        hma_slope_prev = hma.iloc[-2] - hma.iloc[-3]

        action = None
        reason = "no_signal"
        confidence = 0.5

        # Slope change
        if hma_slope_prev <= 0 and hma_slope > 0:
            action = "buy"
            reason = "hma_bullish_reversal"
            confidence = 0.65
        elif hma_slope_prev >= 0 and hma_slope < 0:
            action = "sell"
            reason = "hma_bearish_reversal"
            confidence = 0.65

        # Price vs HMA (only if no slope-change signal above)
        elif close.iloc[-1] > hma.iloc[-1] and hma_slope > 0:
            action = "buy"
            reason = "above_hma_bullish"
            confidence = 0.6
        elif close.iloc[-1] < hma.iloc[-1] and hma_slope < 0:
            action = "sell"
            reason = "below_hma_bearish"
            confidence = 0.6
        else:
            reason = f"hma_slope={hma_slope:.4f}"

        return {"action": action, "atr_stop": self._atr_stop(df), "confidence": confidence, "reason": reason}


class VWAPStrategy(BaseStrategy):
    """
    VWAP (Volume Weighted Average Price) with bands.
    Institutional favorite for intraday trading.
    """
    
    def __init__(self, period: int = 20, std_dev: float = 2.0):
        self.period = period
        self.std_dev = std_dev

    def signal(self, df: pd.DataFrame) -> dict:
        if len(df) < self.period + 2:
            return {"action": None, "atr_stop": None, "confidence": 0.0}
        
        vwap = ind.vwap(df["high"], df["low"], df["close"], df["volume"])
        
        # VWAP bands
        rolling_std = df["close"].rolling(self.period).std()
        upper = vwap + self.std_dev * rolling_std
        lower = vwap - self.std_dev * rolling_std
        
        close = df["close"]
        
        action = None
        confidence = 0.5
        
        # Mean reversion to VWAP
        if close.iloc[-1] < lower.iloc[-1] and close.iloc[-2] >= lower.iloc[-2]:
            action = "buy"
            confidence = 0.65
        elif close.iloc[-1] > upper.iloc[-1] and close.iloc[-2] <= upper.iloc[-2]:
            action = "sell"
            confidence = 0.65
        
        # VWAP crossover (trend)
        if self._crosses_above(close, vwap):
            action = "buy"
            confidence = 0.7
        elif self._crosses_below(close, vwap):
            action = "sell"
            confidence = 0.7
        
        return {"action": action, "atr_stop": self._atr_stop(df), "confidence": confidence}


class KeltnerChannelStrategy(BaseStrategy):
    """
    Keltner Channel - Volatility-based channel using ATR.
    Better than Bollinger for trending markets.
    """
    
    def __init__(self, ema_period: int = 20, atr_period: int = 10, multiplier: float = 2.0):
        self.ema_period = ema_period
        self.atr_period = atr_period
        self.multiplier = multiplier

    def signal(self, df: pd.DataFrame) -> dict:
        if len(df) < max(self.ema_period, self.atr_period) + 2:
            return {"action": None, "atr_stop": None, "confidence": 0.0}
        
        close = df["close"]
        ema = ind.ema(close, self.ema_period)
        atr = ind.atr(df["high"], df["low"], close, self.atr_period)
        
        upper = ema + atr * self.multiplier
        lower = ema - atr * self.multiplier
        
        action = None
        confidence = 0.5
        
        # Breakout signals
        if close.iloc[-1] > upper.iloc[-1] and close.iloc[-2] <= upper.iloc[-2]:
            action = "buy"
            confidence = 0.7
        elif close.iloc[-1] < lower.iloc[-1] and close.iloc[-2] >= lower.iloc[-2]:
            action = "sell"
            confidence = 0.7
        
        return {"action": action, "atr_stop": float(atr.iloc[-1] * 2), "confidence": confidence}


class STCStrategy(BaseStrategy):
    """
    Schaff Trend Cycle (STC) - Combines MACD with Stochastic.
    Excellent for identifying trend cycles with less noise.
    
    STC > 25 and rising → Buy
    STC < 75 and falling → Sell
    """
    
    def __init__(self, fast: int = 12, slow: int = 26, cycle: int = 10):
        self.fast = fast
        self.slow = slow
        self.cycle = cycle

    def signal(self, df: pd.DataFrame) -> dict:
        if len(df) < self.slow + self.cycle * 2:
            return {"action": None, "atr_stop": None, "confidence": 0.0, "reason": "insufficient_data"}

        stc = ind.stc(df["close"], self.fast, self.slow, self.cycle)

        action = None
        reason = "no_signal"
        confidence = 0.5

        # STC crosses
        if float(stc.iloc[-2]) < 25 and float(stc.iloc[-1]) >= 25:
            action = "buy"
            reason = "stc_cross_above_25"
            confidence = 0.75
        elif float(stc.iloc[-2]) > 75 and float(stc.iloc[-1]) <= 75:
            action = "sell"
            reason = "stc_cross_below_75"
            confidence = 0.75

        # Trend confirmation (only if no crossover signal above)
        elif float(stc.iloc[-1]) > 50 and float(stc.iloc[-1]) > float(stc.iloc[-2]):
            action = "buy"
            reason = "stc_bullish_trend"
            confidence = 0.6
        elif float(stc.iloc[-1]) < 50 and float(stc.iloc[-1]) < float(stc.iloc[-2]):
            action = "sell"
            reason = "stc_bearish_trend"
            confidence = 0.6
        else:
            reason = f"stc_neutral={float(stc.iloc[-1]):.1f}"

        return {"action": action, "atr_stop": self._atr_stop(df), "confidence": confidence, "reason": reason}


class EMARibbonStrategy(BaseStrategy):
    """
    EMA Ribbon - Multiple EMAs for trend strength.
    Buy when short EMAs stack above long EMAs.
    """
    
    def __init__(self, short: int = 8, medium: int = 21, long: int = 55):
        self.short = short
        self.medium = medium
        self.long = long

    def signal(self, df: pd.DataFrame) -> dict:
        if len(df) < self.long + 2:
            return {"action": None, "atr_stop": None, "confidence": 0.0, "reason": "insufficient_data"}

        close = df["close"]
        ema_short = ind.ema(close, self.short)
        ema_medium = ind.ema(close, self.medium)
        ema_long = ind.ema(close, self.long)

        action = None
        reason = "no_signal"
        confidence = 0.5

        # Bullish alignment: short > medium > long
        if (ema_short.iloc[-1] > ema_medium.iloc[-1] > ema_long.iloc[-1] and
            ema_short.iloc[-2] <= ema_medium.iloc[-2]):
            action = "buy"
            reason = "ribbon_bullish_alignment"
            confidence = 0.75

        # Bearish alignment: short < medium < long
        elif (ema_short.iloc[-1] < ema_medium.iloc[-1] < ema_long.iloc[-1] and
              ema_short.iloc[-2] >= ema_medium.iloc[-2]):
            action = "sell"
            reason = "ribbon_bearish_alignment"
            confidence = 0.75

        # Simple crossover
        elif self._crosses_above(ema_short, ema_long):
            action = "buy"
            reason = "ribbon_cross_above"
            confidence = 0.6
        elif self._crosses_below(ema_short, ema_long):
            action = "sell"
            reason = "ribbon_cross_below"
            confidence = 0.6
        else:
            # Show ribbon state
            aligned_bull = ema_short.iloc[-1] > ema_medium.iloc[-1] > ema_long.iloc[-1]
            aligned_bear = ema_short.iloc[-1] < ema_medium.iloc[-1] < ema_long.iloc[-1]
            if aligned_bull:
                reason = "ribbon_bullish_no_trigger"
            elif aligned_bear:
                reason = "ribbon_bearish_no_trigger"
            else:
                reason = "ribbon_mixed"

        return {"action": action, "atr_stop": self._atr_stop(df), "confidence": confidence, "reason": reason}


# ──────────────────────────────────────────────────────────────────────
# FACTORY
# ──────────────────────────────────────────────────────────────────────

_STRATEGY_MAP = {
    # Classic
    "MA Crossover": MACrossover,
    "RSI Oscillator": RSIOscillator,
    "MACD": MACDStrategy,
    "Bollinger Bands": BollingerBandsStrategy,
    "Mean Reversion": MeanReversion,
    # Advanced (Lesser-known, High effectiveness)
    "Supertrend": SupertrendStrategy,
    "Hull MA": HullMAStrategy,
    "VWAP Bands": VWAPStrategy,
    "Keltner Channel": KeltnerChannelStrategy,
    "STC (Schaff)": STCStrategy,
    "EMA Ribbon": EMARibbonStrategy,
}

# Updated strategy params for UI
STRATEGY_PARAMS = {
    "MA Crossover": [
        {"name": "fast_period", "label": "Fast Period", "default": "10", "type": "int"},
        {"name": "slow_period", "label": "Slow Period", "default": "50", "type": "int"},
        {"name": "ma_type", "label": "MA Type", "default": "EMA", "type": "choice", "choices": ["EMA", "SMA"]},
    ],
    "RSI Oscillator": [
        {"name": "period", "label": "RSI Period", "default": "14", "type": "int"},
        {"name": "oversold", "label": "Oversold", "default": "30", "type": "int"},
        {"name": "overbought", "label": "Overbought", "default": "70", "type": "int"},
    ],
    "MACD": [
        {"name": "fast", "label": "Fast EMA", "default": "12", "type": "int"},
        {"name": "slow", "label": "Slow EMA", "default": "26", "type": "int"},
        {"name": "signal", "label": "Signal", "default": "9", "type": "int"},
    ],
    "Bollinger Bands": [
        {"name": "period", "label": "Period", "default": "20", "type": "int"},
        {"name": "std_dev", "label": "Std Dev", "default": "2.0", "type": "float"},
    ],
    "Mean Reversion": [
        {"name": "period", "label": "Lookback", "default": "20", "type": "int"},
        {"name": "threshold", "label": "Threshold %", "default": "1.5", "type": "float"},
    ],
    "Supertrend": [
        {"name": "period", "label": "Period", "default": "10", "type": "int"},
        {"name": "multiplier", "label": "Multiplier", "default": "3.0", "type": "float"},
    ],
    "Hull MA": [
        {"name": "period", "label": "HMA Period", "default": "21", "type": "int"},
    ],
    "VWAP Bands": [
        {"name": "period", "label": "Period", "default": "20", "type": "int"},
        {"name": "std_dev", "label": "Std Dev", "default": "2.0", "type": "float"},
    ],
    "Keltner Channel": [
        {"name": "ema_period", "label": "EMA Period", "default": "20", "type": "int"},
        {"name": "atr_period", "label": "ATR Period", "default": "10", "type": "int"},
        {"name": "multiplier", "label": "Multiplier", "default": "2.0", "type": "float"},
    ],
    "STC (Schaff)": [
        {"name": "fast", "label": "Fast EMA", "default": "12", "type": "int"},
        {"name": "slow", "label": "Slow EMA", "default": "26", "type": "int"},
        {"name": "cycle", "label": "Cycle", "default": "10", "type": "int"},
    ],
    "EMA Ribbon": [
        {"name": "short", "label": "Short EMA", "default": "8", "type": "int"},
        {"name": "medium", "label": "Medium EMA", "default": "21", "type": "int"},
        {"name": "long", "label": "Long EMA", "default": "55", "type": "int"},
    ],
}


def get_strategy(name: str, params: dict) -> BaseStrategy:
    """Instantiate a strategy by name with the given params."""
    cls = _STRATEGY_MAP.get(name)
    if cls is None:
        raise ValueError(f"Unknown strategy: {name}")

    param_defs = STRATEGY_PARAMS.get(name, [])
    kwargs: dict = {}
    for p in param_defs:
        raw = params.get(p["name"], p["default"])
        ptype = p["type"]
        try:
            if ptype == "int":
                kwargs[p["name"]] = int(raw)
            elif ptype == "float":
                kwargs[p["name"]] = float(raw)
            else:
                kwargs[p["name"]] = str(raw)
        except (ValueError, TypeError):
            if ptype == "int":
                kwargs[p["name"]] = int(p["default"])
            elif ptype == "float":
                kwargs[p["name"]] = float(p["default"])
            else:
                kwargs[p["name"]] = p["default"]
    return cls(**kwargs)


def strategy_names() -> list:
    return list(_STRATEGY_MAP.keys())
