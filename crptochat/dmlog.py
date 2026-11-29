"""Optional, local-only history for direct messages.

Nothing is sent to the relay. Entries are sealed with a key derived from this
machine's identity before they touch the disk, and disappearing messages are
dropped when their timer expires. The feature is opt-in per conversation.

The AAD binds the file to the server, not to a nick: the conversation itself
lives inside the sealed record, so the local index can be read without asking
the user to name every contact first. A line copied from another server will
not decrypt here.
"""

from __future__ import annotations

import hashlib
import json
import os
import time

from . import crypto
from .protocol import b64d, b64e
from .store import config_dir

MAX_ENTRIES = 2000
DIR = "dmlog"


def _folder() -> str:
    path = os.path.join(config_dir(), DIR)
    os.makedirs(path, mode=0o700, exist_ok=True)
    return path


def _path(server_id: str) -> str:
    # A server id ("host:port") is not a portable file name.
    digest = hashlib.sha256(server_id.encode()).hexdigest()[:20]
    return os.path.join(_folder(), digest + ".jsonl")


def _key(identity) -> bytes:
    # The private identity key never leaves this machine; deriving from the
    # public ik would give anyone holding the file the same decryption key.
    return crypto.hkdf(crypto.ed_seed(identity.key), b"crptochat-dm-history")


def _aad(server_id: str) -> bytes:
    return ("crptochat-dm-history|" + server_id).encode()


def _load(identity, server_id: str) -> list[dict]:
    try:
        with open(_path(server_id)) as fh:
            lines = fh.readlines()
    except OSError:
        return []
    out = []
    for line in lines[-MAX_ENTRIES:]:
        try:
            record = json.loads(crypto.unseal(_key(identity), b64d(line.strip()), _aad(server_id)))
        except (ValueError, TypeError, KeyError, crypto.CryptoError):
            continue
        if not (isinstance(record, dict) and record.get("mid") and record.get("conv")):
            continue
        out.append(record)
    return out


def _write(identity, server_id: str, records: list[dict]) -> None:
    path = _path(server_id)
    tmp = path + ".tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        with os.fdopen(fd, "w") as fh:
            for record in records:
                blob = crypto.seal(_key(identity), json.dumps(record).encode(), _aad(server_id))
                fh.write(b64e(blob) + "\n")
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)
    except OSError:
        try:
            os.remove(tmp)
        except OSError:
            pass
        raise


def append(identity, server_id: str, nick: str, entry: dict) -> None:
    """Store one message, encrypted at rest. Callers do the opt-in check."""
    mid = str(entry.get("mid") or "")[:32]
    if not mid:
        return
    conv = str(nick).lower()[:20]
    now = time.time()
    records = [r for r in _load(identity, server_id)
               if not (r.get("ttl") and int(r.get("ts", 0)) + int(r["ttl"]) <= now)]
    records = [r for r in records if r.get("mid") != mid or r.get("conv") != conv]
    records.append({"mid": mid, "conv": conv, "nick": str(entry.get("nick") or "")[:20],
                    "mine": bool(entry.get("mine")), "text": str(entry.get("text") or "")[:4000],
                    "ts": int(entry.get("ts") or now), "ttl": int(entry.get("ttl") or 0),
                    "thread": str(entry.get("thread") or "")[:32]})
    _write(identity, server_id, records[-MAX_ENTRIES:])


def read(identity, server_id: str, nick: str | None = None, limit: int = 200) -> list[dict]:
    """Decrypt the still valid entries, newest last, deduplicated by message id."""
    wanted = nick.lower() if nick else None
    now = time.time()
    out = [r for r in _load(identity, server_id)
           if (wanted is None or r.get("conv") == wanted)
           and not (r.get("ttl") and int(r.get("ts", 0)) + int(r["ttl"]) <= now)]
    return out[-max(0, limit):]


def conversations(identity, server_id: str) -> list[str]:
    """Nicks with entries still on disk (for the local search index)."""
    return sorted({r["conv"] for r in read(identity, server_id, limit=MAX_ENTRIES)})
