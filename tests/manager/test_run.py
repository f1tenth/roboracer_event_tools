"""`run` and `event-tools manage`: the address is printed, Ctrl+C stops cleanly, the
browser is opened only when asked, and a folder that is not an event is refused."""

from __future__ import annotations

import re
import time

import pytest

from event_tools import cli
from event_tools.event.load import EventError
from event_tools.manager import server as srv


@pytest.fixture
def interrupted(monkeypatch):
    """serve_forever raises KeyboardInterrupt at once, as Ctrl+C would."""
    started = []

    def serve(self, poll_interval=0.5):
        started.append(self)
        raise KeyboardInterrupt

    monkeypatch.setattr(srv.ManagerServer, "serve_forever", serve)
    return started


@pytest.fixture
def opened(monkeypatch):
    urls = []
    monkeypatch.setattr(srv.webbrowser, "open", lambda url: urls.append(url))
    return urls


def test_run_prints_the_address_and_stops_on_ctrl_c(example_copy, interrupted, opened, capsys):
    srv.run(example_copy, port=0, open_browser=False)
    out = capsys.readouterr().out
    m = re.search(r"http://127\.0\.0\.1:(\d+)/\?token=([A-Za-z0-9_-]{32,})", out)
    assert m and str(example_copy.resolve()) in out
    assert "Stopped the Event Manager." in out
    server = interrupted[0]
    assert server.port == int(m.group(1)) and server.token == m.group(2)
    assert server.socket.fileno() == -1          # closed
    assert opened == []


def test_run_opens_the_browser_when_asked(example_copy, interrupted, opened, capsys):
    srv.run(example_copy, open_browser=True)
    deadline = time.time() + 5
    while not opened and time.time() < deadline:
        time.sleep(0.02)
    # a one-time launch code, never the token (command lines are visible to all users)
    assert len(opened) == 1 and "/?launch=" in opened[0]
    assert interrupted[0].token not in opened[0]


def test_cli_manage(example_copy, interrupted, opened, capsys):
    assert cli.main(["manage", str(example_copy), "--no-browser"]) == 0
    assert "?token=" in capsys.readouterr().out
    assert opened == []


def test_a_folder_that_is_not_an_event_is_refused(tmp_path, capsys):
    with pytest.raises(EventError):
        srv.create_server(tmp_path)
    assert cli.main(["manage", str(tmp_path), "--no-browser"]) == 1
    assert "not an event folder" in capsys.readouterr().err


def test_explicit_port(example_copy, run_manager):
    first = run_manager(example_copy)
    with pytest.raises(OSError):
        srv.create_server(example_copy, port=first.port)
