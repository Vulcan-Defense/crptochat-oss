"""Paginated local search over the open windows and the encrypted DM index."""

import asyncio

import pytest
from rich.text import Text
from test_e2e import Harness

from crptochat import crypto, notify
from crptochat.client import ChatClient
from crptochat.tui import ChatApp, SearchScreen
from crptochat.store import Identity, Store


@pytest.fixture(autouse=True)
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("CRPTOCHAT_HOME", str(tmp_path / "cfg"))
    monkeypatch.setattr(crypto, "SCRYPT_N", 2 ** 10)
    monkeypatch.setattr(notify, "backend", lambda platform=None, which=None, exists=None: None)
    return tmp_path


def test_search_restores_encrypted_dm_entries_and_pages_results(home):
    async def main():
        async with Harness(home) as h:
            bob = await h.client("bob")
            app = ChatApp(lambda ev: ChatClient("127.0.0.1", h.port, Identity.create("neo", "pw"),
                                                Store(f"127.0.0.1:{h.port}"), ev, tls=False))
            async with app.run_test(size=(130, 40)) as pilot:
                async def wait(cond):
                    for _ in range(400):
                        if cond():
                            return
                        await pilot.pause(0.02)
                    raise AssertionError("condition not reached")

                await wait(lambda: app.client.online)
                app.client.store.set_dm_log("bob", True)
                await bob.send_dm("neo", "palavraindice reservada")
                await wait(lambda: "@bob" in app.buffers and "palavraindice" in
                           " ".join(l.plain for l in app.buffers["@bob"].lines))

                # Simulate a restart: only the encrypted index remains on disk.
                app.buffers["@bob"].lines.clear()
                app.buffers["@bob"].msgs.clear()
                app._search_index = app._dm_index()
                found = app.search_all("PALAVRAINDICE")
                assert [name for name, _ in found] == ["@bob"]
                assert "palavraindice" in found[0][1].plain
                assert "[restaurada]" in found[0][1].plain
                assert not any("palavraindice" in f for f in h.wire)

                # Pagination is real: 120 lines, 50 per page, PageDown advances.
                buf = app.buffer("#lobby")
                for i in range(120):
                    buf.lines.append(Text(f"pagina {i}"))
                app.input.value = "/search pagina"
                await pilot.press("enter")
                await wait(lambda: isinstance(app.screen, SearchScreen))
                screen = app.screen
                assert len(screen.results) == 120
                assert len(screen.found) == 50
                assert "1/3" in screen.query_one("#dlg-hint").content.plain
                screen.action_next_page()
                assert screen.page_start == 50 and len(screen.found) == 50
                assert "2/3" in screen.query_one("#dlg-hint").content.plain
                screen.action_next_page()
                assert screen.page_start == 100 and len(screen.found) == 20
                screen.action_prev_page()
                assert screen.page_start == 50
    asyncio.run(main())
