"""Estado do servidor que sobrevive a restart e limpeza de transferências paradas."""

import time
from pathlib import Path

from crptochat.server import Server


class Side:
    def __init__(self):
        self.sent = []

    def send(self, msg):
        self.sent.append(msg)


def test_mail_salt_is_persisted(tmp_path):
    first = Server(str(tmp_path / "srv"), reg_limit=0)
    salt = first._mail_salt
    first.db.close()
    second = Server(str(tmp_path / "srv"), reg_limit=0)
    assert second._mail_salt == salt
    second.db.close()


def test_stale_transfers_are_ended(tmp_path):
    server = Server(str(tmp_path / "srv"), reg_limit=0)
    old, fresh = Side(), Side()
    server.transfers["old"] = {"from": old, "to": fresh, "accepted": False,
                               "at": time.monotonic() - 1000}
    server.transfers["fresh"] = {"from": fresh, "to": old, "accepted": True,
                                 "at": time.monotonic()}
    assert server.purge_transfers() == 1
    assert list(server.transfers) == ["fresh"]
    assert any(m.get("t") == "file_cancel" for m in fresh.sent)
    server.db.close()
