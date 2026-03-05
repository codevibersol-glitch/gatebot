"""gatebot/utils/formatting.py — Price / quantity / percentage formatters."""

from gatebot.config import GREEN, RED


def fmt_price(price, decimals: int = 4) -> str:
    try:
        return f"{float(price):,.{decimals}f}"
    except (TypeError, ValueError):
        return str(price)


def fmt_pct(pct, sign: bool = True) -> str:
    try:
        v = float(pct)
        prefix = "+" if sign and v >= 0 else ""
        return f"{prefix}{v:.2f}%"
    except (TypeError, ValueError):
        return str(pct)


def fmt_qty(qty, decimals: int = 6) -> str:
    try:
        return f"{float(qty):.{decimals}f}"
    except (TypeError, ValueError):
        return str(qty)


def fmt_usd(amount) -> str:
    try:
        return f"${float(amount):,.2f}"
    except (TypeError, ValueError):
        return str(amount)


def pct_color(pct) -> str:
    """Return GREEN or RED color string based on sign."""
    try:
        return GREEN if float(pct) >= 0 else RED
    except (TypeError, ValueError):
        return GREEN


def short_time(dt_str: str) -> str:
    """'2024-01-15 14:23:00' → '14:23:00'"""
    try:
        return str(dt_str).split(" ")[-1].split(".")[0]
    except Exception:
        return str(dt_str)
