"""Registered devices are opt-in and never replace the nickname's Ed25519 key."""

import pytest
from test_e2e import Harness, run, until

from crptochat import crypto


@pytest.fixture(autouse=True)
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("CRPTOCHAT_HOME", str(tmp_path / "cfg"))
    monkeypatch.setattr(crypto, "SCRYPT_N", 2 ** 10)
    return tmp_path


def test_devices_use_the_same_identity_key_and_tfu_survives(home):
    async def main():
        async with Harness(home) as h:
            alice = await h.client("alice")
            ident = alice.identity
            fingerprint = crypto.fingerprint(ident.ik)[:16]

            reply = await alice.device_add("notebook", "notebook de casa")
            assert reply["device"] == "notebook"
            devices, required = await alice.devices()
            assert [d["id"] for d in devices] == ["notebook"]
            assert devices[0]["fp"] == fingerprint and not devices[0]["revoked"]
            assert not required

            # The registration only writes a device row: the nick's key is untouched.
            row = h.server.db.execute("SELECT ik FROM users WHERE nick_lower='alice'").fetchone()
            assert bytes(row[0]) == ident.ik
            # The label is ordinary routing metadata, not a message body.
            assert any('"t": "device_add"' in frame and '"dev": "notebook"' in frame for frame in h.wire)

            logged = await h.client("alice", identity=ident, device_id="notebook")
            assert logged.online and logged.device_id == "notebook"
            assert await logged.device_require(True) is True

            # An old-style client (no device field) is refused when require_device is on.
            old = await h.client("alice", identity=ident)
            fatal = [d for k, d in old.events if k == "fatal"]
            assert fatal and fatal[0]["code"] == "device_required"

            assert h.server.admin({"op": "device_revoke", "nick": "alice", "id": "notebook"})["ok"]
            again = await h.client("alice", identity=ident, device_id="notebook")
            fatal = [d for k, d in again.events if k == "fatal"]
            assert fatal and fatal[0]["code"] == "device_revoked"

            # The peers still pin the same fingerprint: no key rotation happened.
            bob = await h.client("bob")
            peer = await bob.resolve("alice")
            assert crypto.fingerprint(peer.ik)[:16] == fingerprint
            await until(lambda: bob.online)
    run(main())


def test_device_ids_are_validated_and_guest_sessions_cannot_use_them(home):
    async def main():
        async with Harness(home) as h:
            alice = await h.client("alice")
            with pytest.raises(Exception):
                await alice.device_add("x")                    # too short
            with pytest.raises(Exception):
                await alice.device_add("id com espaço")

            # A guest uses a derived nick and an ephemeral identity.
            from crptochat.store import Identity
            ident = Identity("anon", crypto.ed_generate())
            anon = await h.client(crypto.guest_nick(ident.ik), identity=ident, guest=True,
                                  device_id="notebook")
            fatal = [d for k, d in anon.events if k == "fatal"]
            assert fatal and fatal[0]["code"] == "bad_request"
    run(main())
