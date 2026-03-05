"""
gatebot/utils/credentials.py
Encrypted local credential storage.

Keys are encrypted with AES-128 (Fernet) derived from a master password
via PBKDF2-HMAC-SHA256. Stored at ~/.gatebot/credentials.enc (JSON inside).
Never stores the master password itself.
"""

import os
import json
import base64
import hashlib
import logging
from pathlib import Path

from cryptography.fernet import Fernet, InvalidToken

logger = logging.getLogger("gatebot.credentials")

_CREDS_DIR  = Path.home() / ".gatebot"
_CREDS_FILE = _CREDS_DIR / "credentials.enc"
_SALT_FILE  = _CREDS_DIR / "salt"
_ITERATIONS = 400_000


def _derive_key(password: str, salt: bytes) -> bytes:
    """PBKDF2-HMAC-SHA256 → 32-byte key → URL-safe base64 for Fernet."""
    raw = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, _ITERATIONS)
    return base64.urlsafe_b64encode(raw)


def _get_or_create_salt() -> bytes:
    _CREDS_DIR.mkdir(exist_ok=True)
    if _SALT_FILE.exists():
        return _SALT_FILE.read_bytes()
    salt = os.urandom(16)
    _SALT_FILE.write_bytes(salt)
    return salt


def save_credentials(api_key: str, api_secret: str, mode: str, product_type: str,
                     master_password: str) -> None:
    """Encrypt and save credentials to disk."""
    salt  = _get_or_create_salt()
    key   = _derive_key(master_password, salt)
    f     = Fernet(key)
    payload = json.dumps({"api_key": api_key, "api_secret": api_secret, "mode": mode, "product_type": product_type})
    token   = f.encrypt(payload.encode())
    _CREDS_DIR.mkdir(exist_ok=True)
    _CREDS_FILE.write_bytes(token)
    logger.info(f"Credentials saved to {_CREDS_FILE}")


def load_credentials(master_password: str) -> dict:
    """
    Decrypt and return credentials dict: {api_key, api_secret, mode}.
    Returns None if file not found or password is wrong.
    """
    if not _CREDS_FILE.exists() or not _SALT_FILE.exists():
        return None
    try:
        salt  = _SALT_FILE.read_bytes()
        key   = _derive_key(master_password, salt)
        f     = Fernet(key)
        raw   = f.decrypt(_CREDS_FILE.read_bytes())
        return json.loads(raw.decode())
    except InvalidToken:
        return None   # wrong password
    except Exception as e:
        logger.error(f"load_credentials: {e}")
        return None


def delete_credentials() -> bool:
    """Remove stored credentials from disk."""
    deleted = False
    for p in (_CREDS_FILE, _SALT_FILE):
        if p.exists():
            p.unlink()
            deleted = True
    if deleted:
        logger.info("Saved credentials deleted")
    return deleted


def credentials_exist() -> bool:
    return _CREDS_FILE.exists() and _SALT_FILE.exists()
