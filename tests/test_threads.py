"""Threads and typing indicators: encrypted inside the body/direct envelope."""

import asyncio
import json

import pytest
from test_e2e import Harness, messages, run, until

from crptochat import crypto


@pytest.fixture(autouse=True)
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("CRPTOCHAT_HOME", str(tmp_path / "cfg"))
    monkeypatch.setattr(crypto, "SCRYPT_N", 2 ** 10)
    return tmp_path


def events(client, kind):
    return [d for k, d in client.events if k == kind]


async def lobby(alice, bob):
    await alice.join("#lobby")
    await bob.join("#lobby")
    await until(lambda: bob.key in alice.channels["#lobby"].recv and alice.key in bob.channels["#lobby"].recv)


def test_thread_id_is_encrypted_and_reaches_the_ui(home):
    async def main():
        async with Harness(home) as h:
            alice, bob = await h.client("alice"), await h.client("bob")
            await lobby(alice, bob)
            root = alice.send_message("#lobby", "tópico")
            await until(lambda: len(messages(bob)) == 1)
            alice.send_message("#lobby", "resposta", extra={"th": root})
            await until(lambda: len(messages(bob)) == 2)

            assert [d.get("thread") for d in events(bob, "message")] == [None, root]
            assert events(alice, "message")[-1]["thread"] == root
            assert [d.get("reply") for d in events(bob, "message")] == [None, None]
            frames = [json.loads(f) for f in h.wire if '"t": "msg"' in f]
            assert all("th" not in f for f in frames)
            assert all("thread" not in f for f in frames)
            assert "resposta" not in "".join(h.wire)
    run(main())


def test_thread_command_annotates_a_dm(home):
    async def main():
        async with Harness(home) as h:
            alice, bob = await h.client("alice"), await h.client("bob")
            root = await alice.send_dm("bob", "pergunta")
            await until(lambda: len(messages(bob, "@alice")) == 1)
            await alice.annotate("@bob", "thread", {"id": root, "n": "alice", "text": "pergunta"}, "resposta")
            await until(lambda: len(messages(bob, "@alice")) == 2)
            assert events(bob, "message")[-1]["thread"] == root
            assert not any("th" in json.loads(f) for f in h.wire)
    run(main())


def test_typing_is_live_private_and_throttled(home):
    async def main():
        async with Harness(home) as h:
            alice, bob = await h.client("alice"), await h.client("bob")
            # exchange capabilities without putting a message in the conversation
            peer = await alice.resolve("bob")
            assert await alice.peer_supports(peer, "typ")
            await until(lambda: "typ" in (alice.peers["bob"].caps or set()))
            assert "typ" in (bob.peers["alice"].caps or set())

            alice.notify_typing("bob")
            await until(lambda: events(bob, "typing"))
            assert events(bob, "typing")[-1]["active"] is True
            alice.notify_typing("bob")            # throttled: no second frame
            await asyncio.sleep(0.1)
            assert len(events(bob, "typing")) == 1

            alice.notify_typing("bob", False)
            await until(lambda: len(events(bob, "typing")) == 2)
            assert events(bob, "typing")[-1]["active"] is False
            assert messages(bob) == []
            assert all('"k": "typ"' not in f for f in h.wire)
            assert all('"typ"' not in f for f in h.wire)
    run(main())
