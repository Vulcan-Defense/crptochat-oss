"""Optional TOTP second factor, using only the standard library.

The server stores the shared secret sealed with its own key; nothing here
changes the nickname's identity key or the end-to-end encryption. Recovery
codes are longer than TOTP codes so the two can never be confused.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import os
import struct
import time

DIGITS = 6
PERIOD = 30
WINDOW = 1
RECOVERY_DIGITS = 8
RECOVERY_COUNT = 8
SECRET_BYTES = 20


def secret() -> bytes:
    return os.urandom(SECRET_BYTES)


def totp(key: bytes, counter: int, digits: int = DIGITS, period: int = PERIOD) -> str:
    """RFC 6238 with HMAC-SHA256, for a given time step (not seconds)."""
    mac = hmac.new(key, struct.pack(">Q", counter), hashlib.sha256).digest()
    offset = mac[-1] & 0x0F
    value = struct.unpack(">I", mac[offset:offset + 4])[0] & 0x7FFFFFFF
    return f"{value % 10 ** digits:0{digits}d}"


def verify(key: bytes, code: str, now: float | None = None,
           digits: int = DIGITS, period: int = PERIOD, window: int = WINDOW) -> int | None:
    """Return the accepted time step, or None. The caller rejects replays."""
    if not isinstance(code, str) or not code.isdigit() or len(code) != digits:
        return None
    step = int((time.time() if now is None else now) // period)
    for counter in range(step - window, step + window + 1):
        if counter < 0:
            continue
        if hmac.compare_digest(code, totp(key, counter, digits, period)):
            return counter
    return None


def base32(key: bytes) -> str:
    return base64.b32encode(key).decode().rstrip("=")


def uri(nick: str, key: bytes, issuer: str = "crptochat") -> str:
    from urllib.parse import quote
    label = quote(f"{issuer}:{nick}", safe="")
    params = f"?secret={base32(key)}&issuer={quote(issuer, safe='')}&algorithm=SHA256&digits=6&period=30"
    return f"otpauth://totp/{label}{params}"


def recovery_codes() -> list[str]:
    return [f"{int.from_bytes(os.urandom(4), 'big') % 10 ** RECOVERY_DIGITS:0{RECOVERY_DIGITS}d}"
            for _ in range(RECOVERY_COUNT)]


def code_tag(salt: bytes, code: str) -> bytes:
    return hmac.new(salt, b"crptochat-recovery|" + str(code).encode(), hashlib.sha256).digest()
