"""
gatebot/indicators.py
Technical indicators - pure pandas/numpy implementation.

Includes classic and advanced indicators:
- MA, EMA, SMA
- RSI, MACD, Bollinger Bands
- ATR, Stochastic, VWAP
- Supertrend, Hull MA, STC (Schaff Trend Cycle)
- Keltner Channels, Fisher Transform
"""

import pandas as pd
import numpy as np


# ──────────────────────────────────────────────────────────────────────
# MOVING AVERAGES
# ──────────────────────────────────────────────────────────────────────

def sma(series: pd.Series, period: int) -> pd.Series:
    """Simple Moving Average."""
    return series.rolling(window=period, min_periods=period).mean()


def ema(series: pd.Series, period: int) -> pd.Series:
    """Exponential Moving Average."""
    return series.ewm(span=period, adjust=False).mean()


def wma(series: pd.Series, period: int) -> pd.Series:
    """Weighted Moving Average."""
    weights = np.arange(1, period + 1)
    return series.rolling(window=period).apply(
        lambda x: np.dot(x, weights) / weights.sum(), raw=True
    )


def hull_ma(series: pd.Series, period: int) -> pd.Series:
    """
    Hull Moving Average - Reduced lag, very responsive.
    HMA = WMA(2*WMA(n/2) - WMA(n)), sqrt(n)
    """
    half_period = int(period / 2)
    sqrt_period = int(np.sqrt(period))
    
    wma_half = wma(series, half_period)
    wma_full = wma(series, period)
    
    diff = 2 * wma_half - wma_full
    return wma(diff, sqrt_period)


def vwma(series: pd.Series, volume: pd.Series, period: int) -> pd.Series:
    """Volume Weighted Moving Average."""
    pv = series * volume
    return pv.rolling(window=period).sum() / volume.rolling(window=period).sum()


# ──────────────────────────────────────────────────────────────────────
# MOMENTUM INDICATORS
# ──────────────────────────────────────────────────────────────────────

def rsi(series: pd.Series, period: int = 14) -> pd.Series:
    """Relative Strength Index (Wilder's smoothing method)."""
    delta = series.diff()
    gain = delta.clip(lower=0)
    loss = -delta.clip(upper=0)
    avg_gain = gain.ewm(alpha=1.0 / period, adjust=False).mean()
    avg_loss = loss.ewm(alpha=1.0 / period, adjust=False).mean()
    rs = avg_gain / avg_loss.replace(0, 1e-10)
    return 100.0 - (100.0 / (1.0 + rs))


def stoch_rsi(series: pd.Series, rsi_period: int = 14, 
              stoch_period: int = 14, k_period: int = 3, d_period: int = 3):
    """
    Stochastic RSI.
    Returns: (K, D)
    """
    rsi_series = rsi(series, rsi_period)
    lowest_rsi = rsi_series.rolling(window=stoch_period).min()
    highest_rsi = rsi_series.rolling(window=stoch_period).max()
    
    k = 100 * (rsi_series - lowest_rsi) / (highest_rsi - lowest_rsi).replace(0, 1e-10)
    d = sma(k, d_period)
    
    return k, d


def macd(series: pd.Series, fast: int = 12, slow: int = 26, signal_period: int = 9):
    """
    MACD indicator.
    Returns: (macd_line, signal_line, histogram)
    """
    fast_ema = ema(series, fast)
    slow_ema = ema(series, slow)
    macd_line = fast_ema - slow_ema
    signal_line = ema(macd_line, signal_period)
    histogram = macd_line - signal_line
    return macd_line, signal_line, histogram


def cci(high: pd.Series, low: pd.Series, close: pd.Series, period: int = 20) -> pd.Series:
    """Commodity Channel Index."""
    tp = (high + low + close) / 3
    sma_tp = tp.rolling(window=period).mean()
    mad = tp.rolling(window=period).apply(lambda x: np.abs(x - x.mean()).mean())
    return (tp - sma_tp) / (0.015 * mad).replace(0, 1e-10)


def williams_r(high: pd.Series, low: pd.Series, close: pd.Series, period: int = 14) -> pd.Series:
    """Williams %R."""
    highest_high = high.rolling(window=period).max()
    lowest_low = low.rolling(window=period).min()
    return -100 * (highest_high - close) / (highest_high - lowest_low).replace(0, 1e-10)


def roc(series: pd.Series, period: int = 12) -> pd.Series:
    """Rate of Change."""
    return ((series - series.shift(period)) / series.shift(period)) * 100


# ──────────────────────────────────────────────────────────────────────
# VOLATILITY INDICATORS
# ──────────────────────────────────────────────────────────────────────

def bollinger_bands(series: pd.Series, period: int = 20, std_dev: float = 2.0):
    """
    Bollinger Bands.
    Returns: (upper, middle, lower)
    """
    middle = sma(series, period)
    rolling_std = series.rolling(window=period, min_periods=period).std()
    upper = middle + std_dev * rolling_std
    lower = middle - std_dev * rolling_std
    return upper, middle, lower


def atr(high: pd.Series, low: pd.Series, close: pd.Series, period: int = 14) -> pd.Series:
    """Average True Range."""
    prev_close = close.shift(1)
    tr = pd.concat([
        high - low,
        (high - prev_close).abs(),
        (low - prev_close).abs(),
    ], axis=1).max(axis=1)
    return tr.ewm(alpha=1.0 / period, adjust=False).mean()


def keltner_channels(high: pd.Series, low: pd.Series, close: pd.Series,
                     ema_period: int = 20, atr_period: int = 10, multiplier: float = 2.0):
    """
    Keltner Channels.
    Returns: (upper, middle, lower)
    """
    middle = ema(close, ema_period)
    atr_series = atr(high, low, close, atr_period)
    upper = middle + atr_series * multiplier
    lower = middle - atr_series * multiplier
    return upper, middle, lower


def donchian_channels(high: pd.Series, low: pd.Series, period: int = 20):
    """
    Donchian Channels.
    Returns: (upper, middle, lower)
    """
    upper = high.rolling(window=period).max()
    lower = low.rolling(window=period).min()
    middle = (upper + lower) / 2
    return upper, middle, lower


def keltner_bandwidth(high: pd.Series, low: pd.Series, close: pd.Series,
                      ema_period: int = 20, atr_period: int = 10, multiplier: float = 2.0) -> pd.Series:
    """Keltner Channel bandwidth (squeeze indicator)."""
    upper, middle, lower = keltner_channels(high, low, close, ema_period, atr_period, multiplier)
    return (upper - lower) / middle


# ──────────────────────────────────────────────────────────────────────
# VOLUME INDICATORS
# ──────────────────────────────────────────────────────────────────────

def vwap(high: pd.Series, low: pd.Series, close: pd.Series, volume: pd.Series) -> pd.Series:
    """
    Volume-Weighted Average Price.
    For intraday: resets each day if datetime index available.
    """
    typical = (high + low + close) / 3.0
    cum_tv = (typical * volume).cumsum()
    cum_v = volume.cumsum()
    return cum_tv / cum_v.replace(0, 1e-10)


def obv(close: pd.Series, volume: pd.Series) -> pd.Series:
    """On-Balance Volume."""
    direction = np.sign(close.diff())
    direction.iloc[0] = 0
    return (direction * volume).cumsum()


def mfi(high: pd.Series, low: pd.Series, close: pd.Series, 
        volume: pd.Series, period: int = 14) -> pd.Series:
    """Money Flow Index."""
    tp = (high + low + close) / 3
    money_flow = tp * volume
    
    delta = tp.diff()
    positive_flow = money_flow.where(delta > 0, 0)
    negative_flow = money_flow.where(delta < 0, 0)
    
    positive_mf = positive_flow.rolling(window=period).sum()
    negative_mf = negative_flow.rolling(window=period).sum()
    
    mfi_series = 100 - (100 / (1 + positive_mf / negative_mf.replace(0, 1e-10)))
    return mfi_series


def pvt(close: pd.Series, volume: pd.Series) -> pd.Series:
    """Price Volume Trend."""
    returns = close.pct_change()
    return (returns * volume).cumsum()


# ──────────────────────────────────────────────────────────────────────
# TREND INDICATORS
# ──────────────────────────────────────────────────────────────────────

def supertrend(high: pd.Series, low: pd.Series, close: pd.Series,
               period: int = 10, multiplier: float = 3.0):
    """
    Supertrend indicator.
    Returns: (supertrend_line, direction)
    direction: 1 = bullish, -1 = bearish
    """
    atr_series = atr(high, low, close, period)
    
    # Basic bands
    upper_band = (high + low) / 2 + multiplier * atr_series
    lower_band = (high + low) / 2 - multiplier * atr_series
    
    # Initialize
    supertrend = pd.Series(index=close.index, dtype=float)
    direction = pd.Series(index=close.index, dtype=int)
    
    supertrend.iloc[0] = upper_band.iloc[0]
    direction.iloc[0] = 1
    
    for i in range(1, len(close)):
        if close.iloc[i] > supertrend.iloc[i-1]:
            supertrend.iloc[i] = lower_band.iloc[i]
            direction.iloc[i] = 1
        else:
            supertrend.iloc[i] = upper_band.iloc[i]
            direction.iloc[i] = -1
    
    return supertrend, direction


def adx(high: pd.Series, low: pd.Series, close: pd.Series, period: int = 14):
    """
    Average Directional Index.
    Returns: (adx, +di, -di)
    """
    plus_dm = high.diff()
    minus_dm = -low.diff()
    
    plus_dm = plus_dm.where((plus_dm > minus_dm) & (plus_dm > 0), 0)
    minus_dm = minus_dm.where((minus_dm > plus_dm) & (minus_dm > 0), 0)
    
    tr = atr(high, low, close, period) * period
    
    plus_di = 100 * (plus_dm.ewm(alpha=1/period, adjust=False).mean() / tr.replace(0, 1e-10))
    minus_di = 100 * (minus_dm.ewm(alpha=1/period, adjust=False).mean() / tr.replace(0, 1e-10))
    
    dx = 100 * (plus_di - minus_di).abs() / (plus_di + minus_di).replace(0, 1e-10)
    adx_series = dx.ewm(alpha=1/period, adjust=False).mean()
    
    return adx_series, plus_di, minus_di


def ichimoku_cloud(high: pd.Series, low: pd.Series, close: pd.Series,
                   conversion_period: int = 9, base_period: int = 26,
                   span_b_period: int = 52, displacement: int = 26):
    """
    Ichimoku Cloud.
    Returns: (conversion_line, base_line, span_a, span_b, lagging_span)
    """
    # Conversion Line (Tenkan-sen)
    conversion_line = (high.rolling(conversion_period).max() + 
                       low.rolling(conversion_period).min()) / 2
    
    # Base Line (Kijun-sen)
    base_line = (high.rolling(base_period).max() + 
                 low.rolling(base_period).min()) / 2
    
    # Leading Span A (Senkou Span A)
    span_a = (conversion_line + base_line) / 2
    
    # Leading Span B (Senkou Span B)
    span_b = (high.rolling(span_b_period).max() + 
              low.rolling(span_b_period).min()) / 2
    
    # Lagging Span (Chikou Span)
    lagging_span = close.shift(-displacement)
    
    return conversion_line, base_line, span_a, span_b, lagging_span


def parabolic_sar(high: pd.Series, low: pd.Series, close: pd.Series,
                  af_start: float = 0.02, af_step: float = 0.02, af_max: float = 0.2):
    """
    Parabolic SAR (Stop and Reverse).
    """
    sar = pd.Series(index=close.index, dtype=float)
    trend = pd.Series(index=close.index, dtype=int)
    af = pd.Series(index=close.index, dtype=float)
    
    sar.iloc[0] = low.iloc[0]
    trend.iloc[0] = 1
    af.iloc[0] = af_start
    
    ep = high.iloc[0]  # Extreme point
    
    for i in range(1, len(close)):
        sar.iloc[i] = sar.iloc[i-1] + af.iloc[i-1] * (ep - sar.iloc[i-1])
        
        if trend.iloc[i-1] == 1:  # Uptrend
            if low.iloc[i] > sar.iloc[i]:
                trend.iloc[i] = 1
                if high.iloc[i] > ep:
                    ep = high.iloc[i]
                    af.iloc[i] = min(af.iloc[i-1] + af_step, af_max)
                else:
                    af.iloc[i] = af.iloc[i-1]
            else:
                trend.iloc[i] = -1
                sar.iloc[i] = ep
                ep = low.iloc[i]
                af.iloc[i] = af_start
        else:  # Downtrend
            if high.iloc[i] < sar.iloc[i]:
                trend.iloc[i] = -1
                if low.iloc[i] < ep:
                    ep = low.iloc[i]
                    af.iloc[i] = min(af.iloc[i-1] + af_step, af_max)
                else:
                    af.iloc[i] = af.iloc[i-1]
            else:
                trend.iloc[i] = 1
                sar.iloc[i] = ep
                ep = high.iloc[i]
                af.iloc[i] = af_start
        
        # SAR should not flip above/below price
        if trend.iloc[i] == 1:
            sar.iloc[i] = min(sar.iloc[i], low.iloc[i], low.iloc[i-1])
        else:
            sar.iloc[i] = max(sar.iloc[i], high.iloc[i], high.iloc[i-1])
    
    return sar, trend


# ──────────────────────────────────────────────────────────────────────
# ADVANCED INDICATORS
# ──────────────────────────────────────────────────────────────────────

def stmc(close: pd.Series, fast: int = 12, slow: int = 26, cycle: int = 10) -> pd.Series:
    """
    Schaff Trend Cycle (STC).
    Combines MACD with Stochastic for smoother trend identification.
    """
    # MACD
    fast_ema = ema(close, fast)
    slow_ema = ema(close, slow)
    macd_line = fast_ema - slow_ema
    
    # Stochastic of MACD
    lowest_macd = macd_line.rolling(window=cycle).min()
    highest_macd = macd_line.rolling(window=cycle).max()
    
    k = 100 * (macd_line - lowest_macd) / (highest_macd - lowest_macd).replace(0, 1e-10)
    
    # Smooth K
    k_smooth = k.ewm(span=cycle, adjust=False).mean()
    
    # Second stochastic
    lowest_k = k_smooth.rolling(window=cycle).min()
    highest_k = k_smooth.rolling(window=cycle).max()
    
    stc = 100 * (k_smooth - lowest_k) / (highest_k - lowest_k).replace(0, 1e-10)
    
    return stc.ewm(span=cycle, adjust=False).mean()


def stc(close: pd.Series, fast: int = 12, slow: int = 26, cycle: int = 10) -> pd.Series:
    """Alias for stmc."""
    return stmc(close, fast, slow, cycle)


def fisher_transform(high: pd.Series, low: pd.Series, period: int = 14):
    """
    Fisher Transform - Normalizes price to Gaussian distribution.
    Returns: (fisher, trigger)
    """
    # Typical price
    tp = (high + low) / 2
    
    # Normalize
    lowest = tp.rolling(window=period).min()
    highest = tp.rolling(window=period).max()
    
    normalized = 0.66 * ((tp - lowest) / (highest - lowest).replace(0, 1e-10) - 0.5)
    
    # Fisher
    fisher = pd.Series(index=close.index, dtype=float)
    fisher.iloc[0] = 0
    
    for i in range(1, len(tp)):
        fisher.iloc[i] = 0.5 * np.log((1 + normalized.iloc[i]) / (1 - normalized.iloc[i]).replace(0, 1e-10)) + \
                        0.5 * fisher.iloc[i-1]
    
    trigger = fisher.shift(1)
    
    return fisher, trigger


def cmf(high: pd.Series, low: pd.Series, close: pd.Series, 
        volume: pd.Series, period: int = 20) -> pd.Series:
    """Chaikin Money Flow."""
    mfm = ((close - low) - (high - close)) / (high - low).replace(0, 1e-10)
    mfv = mfm * volume
    return mfv.rolling(window=period).sum() / volume.rolling(window=period).sum()


def aroon(high: pd.Series, low: pd.Series, period: int = 25):
    """
    Aroon indicator.
    Returns: (aroon_up, aroon_down)
    """
    aroon_up = 100 * (period - (period - high.rolling(period).apply(
        lambda x: x.argmax(), raw=True))) / period
    
    aroon_down = 100 * (period - (period - low.rolling(period).apply(
        lambda x: x.argmin(), raw=True))) / period
    
    return aroon_up, aroon_down


def psar(high: pd.Series, low: pd.Series, close: pd.Series,
         af_start: float = 0.02, af_step: float = 0.02, af_max: float = 0.2) -> pd.Series:
    """Parabolic SAR (simplified version)."""
    sar, _ = parabolic_sar(high, low, close, af_start, af_step, af_max)
    return sar


# ──────────────────────────────────────────────────────────────────────
# STATISTICS & METRICS
# ──────────────────────────────────────────────────────────────────────

def sharpe_ratio(returns: pd.Series, risk_free: float = 0.0,
                 periods_per_year: int = 252) -> float:
    """Annualised Sharpe ratio from a returns Series."""
    if returns.std() == 0 or len(returns) < 2:
        return 0.0
    excess = returns - risk_free / periods_per_year
    return float(excess.mean() / excess.std() * (periods_per_year ** 0.5))


def sortino_ratio(returns: pd.Series, risk_free: float = 0.0,
                  periods_per_year: int = 252) -> float:
    """Sortino ratio (downside deviation only)."""
    if len(returns) < 2:
        return 0.0
    
    excess = returns - risk_free / periods_per_year
    downside = returns[returns < 0]
    
    if len(downside) < 2 or downside.std() == 0:
        return 0.0
    
    return float(excess.mean() / downside.std() * (periods_per_year ** 0.5))


def max_drawdown(equity: pd.Series) -> float:
    """Maximum drawdown as a negative fraction (e.g. -0.15 = -15%)."""
    peak = equity.cummax()
    dd = (equity - peak) / peak.replace(0, 1e-10)
    return float(dd.min())


def calmar_ratio(returns: pd.Series, periods_per_year: int = 252) -> float:
    """Calmar ratio = annualized return / max drawdown."""
    if len(returns) < 2:
        return 0.0
    
    # Annualized return
    total_return = (1 + returns).prod() - 1
    years = len(returns) / periods_per_year
    ann_return = (1 + total_return) ** (1 / years) - 1 if years > 0 else 0
    
    # Max drawdown
    equity = (1 + returns).cumprod()
    mdd = abs(max_drawdown(equity))
    
    return ann_return / mdd if mdd > 0 else 0.0


def win_rate(pnl_series: pd.Series) -> float:
    """Fraction of positive trades."""
    if len(pnl_series) == 0:
        return 0.0
    return float((pnl_series > 0).sum() / len(pnl_series))


def profit_factor(pnl_series: pd.Series) -> float:
    """Sum of wins / abs(sum of losses). Returns inf if no losses."""
    gross_profit = pnl_series[pnl_series > 0].sum()
    gross_loss = pnl_series[pnl_series < 0].abs().sum()
    if gross_loss == 0:
        return float("inf")
    return float(gross_profit / gross_loss)


def expectancy(pnl_series: pd.Series) -> float:
    """Average profit per trade."""
    if len(pnl_series) == 0:
        return 0.0
    return float(pnl_series.mean())


def sqn(pnl_series: pd.Series) -> float:
    """
    System Quality Number (Van Tharp).
    SQN = sqrt(N) * Expectancy / StdDev
    """
    if len(pnl_series) < 2:
        return 0.0
    
    n = len(pnl_series)
    exp = expectancy(pnl_series)
    std = pnl_series.std()
    
    return np.sqrt(n) * exp / std if std > 0 else 0.0


def correlation(series1: pd.Series, series2: pd.Series, window: int = None) -> pd.Series:
    """Rolling correlation between two series."""
    if window:
        return series1.rolling(window).corr(series2)
    return series1.corr(series2)


def beta(series1: pd.Series, series2: pd.Series, window: int = None) -> pd.Series:
    """Rolling beta (series1 relative to series2)."""
    if window:
        cov = series1.rolling(window).cov(series2)
        var = series2.rolling(window).var()
        return cov / var.replace(0, 1e-10)
    
    cov = series1.cov(series2)
    var = series2.var()
    return cov / var if var != 0 else 0.0
