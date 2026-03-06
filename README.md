# GateBot - Gate.io Trading Terminal

<div align="center">

**Automated crypto trading bot with multi-strategy support, real-time scanning, and Telegram notifications**

![Version](https://img.shields.io/badge/version-2.0.0-blue)
![Python](https://img.shields.io/badge/python-3.10+-green)
![Exchange](https://img.shields.io/badge/exchange-Gate.io-orange)

</div>

---

## 🚀 Features

### Core Capabilities
- **Auto-Scanner**: Scans 200+ USDT pairs, scores by multi-strategy consensus, picks top 3
- **Multi-Strategy Support**: 11 built-in strategies (Supertrend, MACD, RSI, Hull MA, VWAP Bands, etc.)
- **Real-Time Position Management**: Live PnL tracking with SL/TP automation
- **Position Recovery**: Automatically recovers open positions on restart (even untracked holdings $2+)
- **Telegram Notifications**: Real-time trade alerts and position summaries
- **Multi-Product Support**: Spot, USDT Futures, Delivery Futures

### Trading Strategies
| Classic | Advanced |
|---------|----------|
| MA Crossover | Supertrend ⭐ |
| RSI Oscillator | Hull MA |
| MACD | VWAP Bands |
| Bollinger Bands | Keltner Channel |
| Mean Reversion | STC (Schaff) |
| | EMA Ribbon |

### UI Features
- **Matrix-style GUI**: Dark terminal theme with live position cards
- **3-Slot Position Display**: Side-by-side live position cards with PnL bars
- **Watchlist**: Real-time ticker grid for 12 default pairs
- **Market Tab**: Live market data with volume filtering
- **Backtest Module**: Test strategies on historical data
- **Stats Dashboard**: Win rate, PnL tracking, trade history

---

## 📦 Installation

### Prerequisites
- Python 3.10 or higher
- Gate.io API credentials ([get them here](https://www.gate.io/settings/api_keys))
- pip (Python package manager)

### Quick Start

```bash
# Clone the repository
git clone https://github.com/codevibersol-glitch/gatebot.git
cd gatebot/gatebot

# Install dependencies
pip install -r requirements.txt

# Run authentication setup (first time only)
python -m gatebot auth

# Start the trading terminal
python -m gatebot
```

---

## 🔐 Authentication Setup

Run the authentication module to configure your Gate.io credentials:

```bash
python -m gatebot auth
```

You'll be prompted for:
1. **API Key** and **API Secret** (from Gate.io)
2. **Trading Mode**: LIVE (real money) or TESTNET (paper trading)
3. **Product Type**: SPOT or FUTURES (USDT)
4. **Master Password**: Encrypts and secures your credentials

Credentials are stored encrypted in `~/.gatebot/credentials.json`

---

## 🎯 Usage

### Starting the Bot

```bash
# GUI Mode (default)
python -m gatebot

# Terminal Mode (htop-style)
python -m gatebot terminal

# Auth Setup
python -m gatebot auth
```

### Auto-Bot Workflow

1. **Click START** in the Bot tab
2. **Automatic Scan**: System scans 200+ pairs, filters by volume ($50k+ 24h)
3. **Strategy Scoring**: Top 30 pairs scored by 5 strategies
4. **Auto-Deploy**: Top 3 pairs get BotConfigs with SL/TP
5. **Live Management**: Bot monitors SL/TP, trails stops, closes positions
6. **Auto-Rescan**: When a position closes, system scans for replacement

### Manual Position Management

- **Force Sell**: Click `[ ✕ FORCE SELL ]` on any position card
- **View Details**: Hover over position cards for full details
- **Trade History**: All entries/exits logged in History tab

---

## ⚙️ Configuration

### Scanner Settings (`config.py`)

```python
SCANNER_STRATEGIES      = ["Supertrend", "EMA Ribbon", "MACD", "RSI", "Hull MA"]
SCANNER_TIMEFRAME       = "5m"
SCANNER_MIN_VOLUME_USD  = 50_000    # 24h volume floor
SCANNER_MIN_VOTES       = 2         # min strategies that must agree
SCANNER_MIN_CONFIDENCE  = 0.55      # avg confidence threshold
SCANNER_MAX_PICKS       = 3         # max simultaneous positions
SCANNER_COOLDOWN_SECONDS = 300     # 5-min cooldown per symbol
```

### Position Defaults

```python
AUTO_DEFAULT_AMOUNT_USD   = 5.0     # USD per trade
AUTO_DEFAULT_SL_PCT       = 2.0     # Stop loss %
AUTO_DEFAULT_TP_PCT       = 1.5     # Take profit %
AUTO_DEFAULT_TRAILING_PCT = 1.5     # Trailing stop %
```

### Default Pairs

```python
DEFAULT_PAIRS = [
    "BTC/USDT", "ETH/USDT", "BNB/USDT", "SOL/USDT", "XRP/USDT",
    "ADA/USDT", "DOGE/USDT", "AVAX/USDT", "DOT/USDT", "LINK/USDT",
    "UNI/USDT", "ATOM/USDT", "LTC/USDT", "BCH/USDT", "NEAR/USDT",
    "PEPE/USDT", "ALGO/USDT", "AGGON/USDT",
    # Leveraged tokens: BTC3L/USDT, ETH3L/USDT, etc.
]
```

### Telegram Notifications

Enable/disable and configure in `config.py`:

```python
TELEGRAM_ENABLED = True
TELEGRAM_BOT_TOKEN = "your_bot_token"
TELEGRAM_CHAT_ID = "your_chat_id"
```

---

## 📁 Project Structure

```
gatebot/
├── __main__.py           # Entry point
├── auth.py               # Authentication module
├── config.py             # Configuration & constants
├── state.py              # Global state management
├── indicators.py         # Technical indicators
│
├── trading/
│   ├── engine.py         # Core trading engine
│   ├── scanner.py        # Auto-scanner module
│   ├── strategies.py     # Trading strategies
│   └── backtest.py       # Backtesting module
│
├── exchange/
│   └── wrapper.py        # Gate.io API wrapper
│
├── ui/
│   ├── app.py            # Main GUI application
│   ├── style.py          # UI styling
│   ├── terminal_app.py   # Terminal UI
│   └── tabs/
│       ├── auth.py       # Auth tab
│       ├── bot.py        # Auto-bot tab
│       ├── market.py     # Market data tab
│       ├── watchlist.py  # Watchlist tab
│       ├── trading.py    # Manual trading tab
│       ├── backtest.py   # Backtest tab
│       ├── stats.py      # Statistics tab
│       └── log.py        # Trade logs tab
│
├── utils/
│   ├── credentials.py    # Credential management
│   ├── websocket_stream.py # Price streaming
│   └── notifications.py  # Telegram notifications
│
└── mcp/                  # MCP integration (optional)
```

---

## 🧪 Testing

```bash
# Test position recovery
python test_positions_simple.py

# Test average cost calculation
python test_average_cost.py

# Test Telegram notifications
python test_telegram_summary.py

# Test MCP integration
python test_mcp_integration.py
```

---

## 📊 Trading Statistics

The bot tracks comprehensive statistics:
- **Total Trades**: Win/loss count
- **Win Rate**: Percentage of profitable trades
- **Total PnL**: Cumulative profit/loss in USD
- **Session PnL**: Current session performance
- **Position History**: Last 50 trades with entry/exit details

---

## 🔒 Security

- **Encrypted Credentials**: AES encryption with master password
- **Local Storage**: Credentials stored locally (`~/.gatebot/`)
- **No Cloud**: All data stays on your machine
- **API Key Permissions**: Use read-only + trade permissions (no withdrawal)

**Recommended API Permissions:**
- ✅ Spot Trading
- ✅ Futures Trading
- ✅ Read-Only (for balance/position queries)
- ❌ Withdrawal (NEVER enable)

---

## ⚠️ Risk Warning

**Cryptocurrency trading involves substantial risk of loss.** This bot is provided as-is for educational and automation purposes only.

- **Never trade more than you can afford to lose**
- **Always use stop-losses**
- **Test in TESTNET mode first**
- **Monitor positions regularly**
- **Past performance does not guarantee future results**

---

## 🐛 Troubleshooting

### Common Issues

**"No USDT pairs found"**
- Check API credentials are valid
- Ensure API keys have trading permissions
- Verify network connection

**"Position recovery failed"**
- Check exchange balance API access
- Ensure symbol format is correct (e.g., "BTC/USDT")

**"Telegram notifications not working"**
- Verify bot token and chat ID
- Check TELEGRAM_ENABLED = True
- Test with `/start` command in Telegram

**"Scanner finds no pairs"**
- Lower `SCANNER_MIN_VOLUME_USD` in config
- Check exchange API rate limits
- Verify market data access

### Logs

Trade logs are written to `trades.log` in the project directory. View with:

```bash
tail -f trades.log
```

---

## 📝 License

This project is provided as-is for educational purposes. See LICENSE file for details.

---

## 🤝 Contributing

1. Fork the repository
2. Create a feature branch (`git checkout -b feature/amazing-feature`)
3. Commit your changes (`git commit -m 'Add amazing feature'`)
4. Push to the branch (`git push origin feature/amazing-feature`)
5. Open a Pull Request

---

## 📞 Support

- **GitHub Issues**: [Report bugs or request features](https://github.com/codevibersol-glitch/gatebot/issues)
- **Documentation**: Check `config.py` for all configurable options

---

<div align="center">

**GateBot v2.0.0** | Built with ❤️ for traders

</div>
