"""Optional TOTP: code in the first auth frame, no challenge, no key change."""

import base64
import time

import pytest
from test_e2e import Harness, run

from crptochat import crypto, mfa


@pytest.fixture(autouse=True)
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("CRPTOCHAT_HOME", str(tmp_path / "cfg"))
    monkeypatch.setattr(crypto, "SCRYPT_N", 2 ** 10)
    return tmp_path


def decode_secret(text: str) -> bytes:
    return base64.b32decode(text + "=" * ((8 - len(text) % 8) % 8))


def test_mfa_enrollment_login_and_single_use_recovery(home):
    async def main():
        async with Harness(home) as h:
            alice = await h.client("alice")
            ident = alice.identity

            result = await alice.mfa_enroll()
            secret = decode_secret(result["secret"])
            assert len(secret) == mfa.SECRET_BYTES
            assert result["uri"].startswith("otpauth://totp/")
            assert len(result["recovery"]) == mfa.RECOVERY_COUNT
            assert all(len(c) == mfa.RECOVERY_DIGITS for c in result["recovery"])

            code = mfa.totp(secret, int(time.time()) // mfa.PERIOD)
            assert await alice.mfa_confirm(code) is True
            status = await alice.mfa_status()
            assert status["mfa"] and status["recovery_left"] == mfa.RECOVERY_COUNT

            # An old client has no code to send: clear error, no stateful challenge.
            old = await h.client("alice", identity=ident)
            fatal = [d for k, d in old.events if k == "fatal"]
            assert fatal and fatal[0]["code"] == "mfa_required"

            # A recovery code works once, and only once.
            recovery = result["recovery"][0]
            logged = await h.client("alice", identity=ident, otp=recovery)
            assert logged.online
            replay = await h.client("alice", identity=ident, otp=recovery)
            fatal = [d for k, d in replay.events if k == "fatal"]
            assert fatal and fatal[0]["code"] == "mfa_invalid"

            # A TOTP code is also accepted, but not twice in the same time step.
            current = mfa.totp(secret, int(time.time()) // mfa.PERIOD)
            totp_client = await h.client("alice", identity=ident, otp=current)
            assert totp_client.online
            replay = await h.client("alice", identity=ident, otp=current)
            fatal = [d for k, d in replay.events if k == "fatal"]
            assert fatal and fatal[0]["code"] == "mfa_invalid"

            # Admin can only show or turn MFA off; it cannot silently enable it.
            assert "error" in h.server.admin({"op": "mfa", "nick": "alice", "set": "on"})
            assert h.server.admin({"op": "mfa", "nick": "alice"})["mfa"] is True

            # Disabling needs a fresh code and keeps the same identity key.
            assert await totp_client.mfa_disable(result["recovery"][1]) is True
            status = await totp_client.mfa_status()
            assert status["mfa"] is False
            row = h.server.db.execute("SELECT ik FROM users WHERE nick_lower='alice'").fetchone()
            assert bytes(row[0]) == ident.ik
    run(main())


def test_mfa_secret_is_sealed_at_rest_and_admin_reset_clears_it(home):
    async def main():
        async with Harness(home) as h:
            alice = await h.client("alice")
            result = await alice.mfa_enroll()
            raw = mfa.base32(decode_secret(result["secret"]))
            with open(h.tmp / "srv" / "registry.db", "rb") as db:
                blob = db.read()
            assert raw.encode() not in blob              # the stored secret is sealed

            code = mfa.totp(decode_secret(result["secret"]), int(time.time()) // mfa.PERIOD)
            assert await alice.mfa_confirm(code) is True
            reply = h.server.admin({"op": "mfa", "nick": "alice", "set": "off"})
            assert reply["ok"] and reply["mfa"] is False and reply["changed"] is True
            assert (await alice.mfa_status())["recovery_left"] == 0
    run(main())
