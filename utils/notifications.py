"""gatebot/utils/notifications.py — Desktop + email alerts."""

import smtplib
import logging
import requests
from email.mime.text import MIMEText

logger = logging.getLogger("gatebot.notifications")

try:
    from plyer import notification as _plyer
    _PLYER = True
except ImportError:
    _PLYER = False


def desktop_notify(title: str, message: str) -> None:
    if not _PLYER:
        return
    try:
        _plyer.notify(title=title, message=message, timeout=8,
                      app_name="Gate.io Bot")
    except Exception as e:
        logger.debug(f"desktop_notify failed: {e}")


def email_notify(cfg: dict, subject: str, body: str) -> bool:
    """
    cfg keys: host, port, username, password, to_email
    Returns True on success.
    """
    try:
        msg = MIMEText(body)
        msg["Subject"] = subject
        msg["From"]    = cfg["username"]
        msg["To"]      = cfg["to_email"]

        with smtplib.SMTP(cfg["host"], int(cfg["port"])) as s:
            s.starttls()
            s.login(cfg["username"], cfg["password"])
            s.sendmail(cfg["username"], cfg["to_email"], msg.as_string())
        return True
    except Exception as e:
        logger.error(f"email_notify failed: {e}")
        return False


def telegram_notify(token: str, chat_id: str, title: str, message: str, parse_mode: str = "Markdown") -> bool:
    """
    Send Telegram message via Bot API.
    
    Args:
        token: Bot token from @BotFather
        chat_id: Target chat ID
        title: Message title (prepended to message)
        message: Message body (supports Markdown or HTML)
        parse_mode: "Markdown" or "HTML" (default: Markdown)
    
    Returns:
        True on success
    """
    try:
        url = f"https://api.telegram.org/bot{token}/sendMessage"
        data = {
            "chat_id": chat_id,
            "text": f"{title}\n\n{message}",
            "parse_mode": parse_mode,
            "disable_web_page_preview": False
        }
        resp = requests.post(url, json=data)
        result = resp.json()
        if result.get("ok"):
            return True
        else:
            logger.error(f"telegram_notify failed: {result}")
            return False
    except Exception as e:
        logger.error(f"telegram_notify failed: {e}")
        return False
