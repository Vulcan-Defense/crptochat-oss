"""Append-only audit log: names and metadata, never message content."""

import json
import os
import sqlite3

import pytest
from test_e2e import Harness, run, until

from crptochat import crypto
from crptochat.admin import Console
from crptochat.server import Server


@pytest.fixture(autouse=True)
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("CRPTOCHAT_HOME", str(tmp_path / "cfg"))
    monkeypatch.setattr(crypto, "SCRYPT_N", 2 ** 10)
    return tmp_path


def test_audit_records_access_and_admin_actions_without_content(home):
    async def main():
        async with Harness(home) as h:
            alice, bob = await h.client("alice"), await h.client("bob")
            await until(lambda: alice.online and bob.online)

            assert h.server.admin({"op": "role", "nick": "bob", "role": "mod"})["ok"]
            h.server.admin({"op": "ban", "nick": "bob", "minutes": 0, "reason": "motivo sigiloso"})
            h.server.admin({"op": "announce", "text": "texto do recado secreto", "level": "info", "days": 0})
            h.server.admin({"op": "notice", "text": "aviso confidencial"})

            report = h.server.audit(verify=True)
            actions = [e["action"] for e in report["entries"]]
            assert actions.count("register") == 2
            assert {"role", "ban", "announce", "notice"} <= set(actions)
            dumped = json.dumps(report, ensure_ascii=False)
            for secret in ("motivo sigiloso", "texto do recado secreto", "aviso confidencial"):
                assert secret not in dumped
            assert report["ok"] and report["checked"] == report["total"] == len(report["entries"])
            assert all(len(e["hash"]) == 16 for e in report["entries"])

            # A stub link keeps the console test portable: Unix sockets are
            # unavailable on some platforms, but the console only needs call().
            class LinkStub:
                def call(self, op, **args):
                    return h.server.admin({"op": op, **args})

            out = []
            Console(LinkStub(), out.append).run(["audit", "verify", "4"])
            text = "\n".join(out)
            assert "evento(s)" in text and "corrente íntegra" in text
            assert "role" in text and "announce" in text
            assert "confidencial" not in text and "sigiloso" not in text
    run(main())


def test_audit_is_append_only_and_detects_a_forged_link(home):
    server = Server(str(home / "srv"))
    try:
        server._audit("role", "neo", "role=admin", actor="admin")
        assert server.audit()["total"] == 1
        with sqlite3.connect(os.path.join(str(home / "srv"), "registry.db")) as db:
            with pytest.raises(sqlite3.IntegrityError):
                db.execute("UPDATE audit_log SET action='falso'")
            with pytest.raises(sqlite3.IntegrityError):
                db.execute("DELETE FROM audit_log")
            db.execute("INSERT INTO audit_log (ts,actor,action,target,detail,prev,hash) "
                       "VALUES (?,?,?,?,?,?,?)", (1, "admin", "role", "neo", "", "0" * 64, "f" * 64))
        report = server.audit(verify=True)
        assert report["ok"] is False and report["broken"] == 2
        assert report["total"] == 2
    finally:
        server.db.close()
