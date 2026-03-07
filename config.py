"""
gatebot/config.py
All application-wide constants, color theme, strategy definitions.
"""

# ── Application ──────────────────────────────────────────────────────────────
APP_NAME        = "Gate.io Trading Terminal"
APP_VERSION     = "2.0.0"
LOG_FILE        = "trades.log"
REFRESH_INTERVAL    = 30   # seconds between automatic data refreshes
BOT_CHECK_INTERVAL  = 60   # default bot strategy evaluation interval (s)
MAX_LOG_LINES       = 300
WATCHLIST_REFRESH   = 5    # seconds between watchlist ticker updates

# ── Trading ───────────────────────────────────────────────────────────────────
TIMEFRAMES = ["1m", "3m", "5m", "15m", "30m", "1h", "2h", "4h", "6h", "12h", "1d"]

# ── Trading Products ────────────────────────────────────────────────────
PRODUCT_TYPES = ["unified", "spot", "futures_usdt", "futures_dlt"]  # unified (recommended), spot, USDT futures, delivery futures

DEFAULT_PAIRS = [
    # Regular Spot
    "BTC/USDT", "ETH/USDT", "BNB/USDT", "SOL/USDT", "XRP/USDT",
    "ADA/USDT", "DOGE/USDT", "AVAX/USDT", "DOT/USDT", "LINK/USDT",
    "UNI/USDT", "ATOM/USDT", "LTC/USDT", "BCH/USDT", "NEAR/USDT",
    "PEPE/USDT", "ALGO/USDT", "AGGON/USDT",
    # Whitelisted Leveraged Tokens
    "BTC3L/USDT", "BTC3S/USDT",   # BTC 3x Long/Short
    "ETH3L/USDT", "ETH3S/USDT",   # ETH 3x Long/Short  (ETH5LUSDT whitelisted too)
    "BTC5L/USDT", "BTC5S/USDT",   # BTC 5x Long/Short
    "ETH5L/USDT", "ETH5S/USDT",   # ETH 5x Long/Short
    "DOGE3L/USDT", "DOGE3S/USDT", # DOGE 3x Long/Short
    "DOGE5L/USDT", "DOGE5S/USDT", # DOGE 5x Long/Short
]

WATCHLIST_DEFAULT = DEFAULT_PAIRS[:12]

STRATEGIES = [
    # Classic (Proven)
    "MA Crossover",
    "RSI Oscillator",
    "MACD",
    "Bollinger Bands",
    "Mean Reversion",
    # Advanced (High effectiveness, lesser-known)
    "Supertrend",        # ⭐ Best for trending crypto markets
    "Hull MA",           # ⭐ Reduced lag, early trend detection
    "VWAP Bands",        # ⭐ Institutional favorite
    "Keltner Channel",   # ⭐ Better than Bollinger for trends
    "STC (Schaff)",      # ⭐ Smooth trend cycle indicator
    "EMA Ribbon",        # ⭐ Multi-MA trend confirmation
]

# Note: Full STRATEGY_PARAMS moved to strategies.py
# This is a minimal reference - the strategies.py file has complete definitions
STRATEGY_PARAMS = {
    # Classic
    "MA Crossover": [
        {"name": "fast", "label": "Fast Period", "default": "10", "type": "int"},
        {"name": "slow", "label": "Slow Period", "default": "50", "type": "int"},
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
    # Advanced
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

# ── Color Theme (Catppuccin Mocha-inspired terminal dark) ─────────────────────
BG_DARKEST  = "#11111b"   # window chrome
BG_DARK     = "#1e1e2e"   # main background
BG_MID      = "#252535"   # panels / cards
BG_PANEL    = "#2e2e45"   # headers / elevated
BG_HOVER    = "#363650"   # hover state
BORDER      = "#45475a"   # subtle border

FG_MAIN     = "#cdd6f4"   # primary text
FG_DIM      = "#6c7086"   # secondary / disabled text
FG_BRIGHT   = "#e6e9f8"   # emphasis text

ACCENT      = "#89b4fa"   # blue accent (links, active tabs)
ACCENT2     = "#cba6f7"   # purple accent
GREEN       = "#a6e3a1"   # profit / buy
RED         = "#f38ba8"   # loss / sell
YELLOW      = "#f9e2af"   # warning
ORANGE      = "#fab387"   # info / neutral
TEAL        = "#94e2d5"   # positions / open

# Chart-specific colors
CANDLE_BULL  = "#26a69a"
CANDLE_BEAR  = "#ef5350"
CHART_GRID   = "#2a2a40"
CHART_BG     = "#181825"

# ── Notifications ──────────────────────────────────────────────────────────────
TELEGRAM_ENABLED = True
TELEGRAM_BOT_TOKEN = "8405807503:AAH_hN-i1cS3SgLrmHF25ZX9aC9GqE2zNQg"
TELEGRAM_CHAT_ID = "6223541103"

FONT_MONO   = ("Consolas", 10)
FONT_MONO_S = ("Consolas", 9)
FONT_MONO_L = ("Consolas", 12)
FONT_BOLD   = ("Consolas", 10, "bold")
FONT_TITLE  = ("Consolas", 14, "bold")

# ── Auto Scanner ──────────────────────────────────────────────────────────────
SCANNER_STRATEGIES   = [
    # Trend-following (best in trending crypto markets)
    "Supertrend", "EMA Ribbon", "Hull MA",
    # Momentum / oscillator
    "MACD", "RSI Oscillator", "STC (Schaff)",
    # Volatility / breakout
    "Keltner Channel", "Bollinger Bands",
]
SCANNER_TIMEFRAME        = "5m"
SCANNER_CONFIRM_TIMEFRAME = ""      # higher-TF trend filter; set "1h" to enable
SCANNER_MIN_VOLUME_USD   = 50_000   # 24h USD volume floor
SCANNER_MIN_VOTES        = 2        # min strategies that must agree
SCANNER_MIN_CONFIDENCE   = 0.52     # min avg confidence of agreeing strategies
SCANNER_MAX_PICKS        = 5        # top N pairs to pre-select (engine enforces 3 open max)
SCANNER_COOLDOWN_SECONDS = 300      # 5-min cooldown per symbol after close
SCANNER_MAX_PAIRS        = 200      # cap on pairs fetched before volume filter
SCANNER_PRESCAN_LIMIT    = 40       # top N pairs by activity to run strategies on
SCANNER_OHLCV_LIMIT      = 200      # candles per pair for strategy computation
SCANNER_ADX_MIN          = 0.0      # ADX hard filter (0 = disabled; used only for scoring)
SCANNER_VOL_SURGE_MIN    = 1.0      # volume surge hard filter (1.0 = disabled)

# Composite score weights  (must sum to 1.0)
SCANNER_W_CONSENSUS  = 0.35
SCANNER_W_CONFIDENCE = 0.30
SCANNER_W_ADX        = 0.15     # NEW: trend strength bonus
SCANNER_W_MOMENTUM   = 0.12
SCANNER_W_VOLUME     = 0.08

# Auto-bot defaults
AUTO_DEFAULT_AMOUNT_USD   = 5.0
AUTO_DEFAULT_SL_PCT       = 2.0
AUTO_DEFAULT_TP_PCT       = 1.5
AUTO_DEFAULT_TRAILING_PCT = 1.5

# Scanner limits
SCANNER_MAX_PAIRS       = 200       # cap on pairs fetched before volume filter
SCANNER_PRESCAN_LIMIT   = 30        # top N pairs by activity to run strategies on
SCANNER_MAX_PICKS       = 3         # max simultaneous positions (matches engine limit)
SCANNER_OHLCV_LIMIT     = 200       # candles per pair for strategy computation

# Futures defaults
AUTO_DEFAULT_LEVERAGE     = 5
AUTO_DEFAULT_MARGIN_MODE  = "isolated"
