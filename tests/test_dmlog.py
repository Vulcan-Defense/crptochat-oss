"""Opt-in DM history: local, encrypted at rest, never sent to the relay."""

import time

import pytest
from test_e2e import Harness, messages, run, until

from crptochat import crypto, dmlog


@pytest.fixture(autouse=True)
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("CRPTOCHAT_HOME", str(tmp_path / "cfg"))
    monkeypatch.setattr(crypto, "SCRYPT_N", 2 ** 10)
    return tmp_path


def test_history_is_opt_in_and_only_the_relay_sees_ciphertext(home):
    async def main():
        async with Harness(home) as h:
            alice, bob = await h.client("alice"), await h.client("bob")
            await alice.send_dm("bob", "não guardada")
            await until(lambda: len(messages(bob, "@alice")) == 1)
            assert alice.dm_history("bob") == []

            alice.store.set_dm_log("bob", True)
            bob.store.set_dm_log("alice", True)
            await alice.send_dm("bob", "guardada localmente")
            await until(lambda: len(messages(bob, "@alice")) == 2)
            await bob.send_dm("alice", "resposta guardada")
            await until(lambda: len(messages(alice, "@bob")) == 1)

            mine = alice.dm_history("bob")
            theirs = bob.dm_history("alice")
            assert [r["text"] for r in mine] == ["guardada localmente", "resposta guardada"]
            assert [r["text"] for r in theirs] == ["guardada localmente", "resposta guardada"]
            assert [r["mine"] for r in mine] == [True, False]
            assert all(r["conv"] == "bob" for r in mine)
            assert all(r["conv"] == "alice" for r in theirs)

            raw = open(dmlog._path(alice.store.server_id)).read()
            assert "guardada" not in raw and "resposta" not in raw
            assert raw.count("\n") == 2                 # deduplicated by message id
            assert not any("guardada" in f or "resposta" in f for f in h.wire)
    run(main())


def test_entries_expire_and_cannot_be_replayed_between_servers(home):
    from crptochat.store import Identity
    ident = Identity.create("alice", "pw")
    now = int(time.time())
    dmlog.append(ident, "srv-a", "bob", {"mid": "a1", "nick": "alice", "text": "velha",
                                         "mine": True, "ts": now - 100, "ttl": 10})
    dmlog.append(ident, "srv-b", "bob", {"mid": "b1", "nick": "alice", "text": "outra",
                                         "mine": True, "ts": now})
    assert dmlog.read(ident, "srv-a", "bob") == []
    assert [r["text"] for r in dmlog.read(ident, "srv-b", "bob")] == ["outra"]
    assert dmlog.conversations(ident, "srv-b") == ["bob"]
    assert dmlog.conversations(ident, "srv-a") == []


def test_history_keeps_the_last_entries_and_deduplicates_by_conversation(home):
    from crptochat.store import Identity
    ident = Identity.create("alice", "pw")
    for i in range(5):
        dmlog.append(ident, "srv", "bob", {"mid": f"m{i}", "nick": "alice", "text": f"texto {i}",
                                           "mine": True, "ts": 1000 + i})
    dmlog.append(ident, "srv", "bob", {"mid": "m4", "nick": "alice", "text": "texto 4 de novo",
                                       "mine": True, "ts": 1004})
    dmlog.append(ident, "srv", "carol", {"mid": "c1", "nick": "carol", "text": "oi",
                                         "mine": False, "ts": 1005})
    assert [r["text"] for r in dmlog.read(ident, "srv", limit=4)] == ["texto 2", "texto 3", "texto 4 de novo", "oi"]
    assert dmlog.conversations(ident, "srv") == ["bob", "carol"]
