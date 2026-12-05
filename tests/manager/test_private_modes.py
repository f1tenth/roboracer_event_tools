"""A private/ folder made by the organizer (say, by copying Google Form exports in with
a file manager) is tightened to 0700: when the manager starts, and before every write
or delete under it. Folders the user does not own, and symlinks, are left alone."""

from __future__ import annotations

import os
import stat

import pytest

from event_tools.manager import files
from event_tools.manager import server as srv

pytestmark = pytest.mark.skipif(os.name != "posix", reason="file modes are POSIX")


def mode(p) -> int:
    return stat.S_IMODE(os.stat(p).st_mode)


@pytest.fixture
def loose_private(example_copy):
    """private/ as a file manager makes it: 0775, holding a 0664 export."""
    d = example_copy / "private"
    d.mkdir()
    os.chmod(d, 0o775)
    export = d / "Registration Form (Responses).csv"
    export.write_text("Name,Email\nA,a@example.org\n")
    os.chmod(export, 0o664)
    return d


def test_start_tightens_a_loose_private_folder(run_manager, example_copy, loose_private):
    c = run_manager(example_copy)
    assert mode(loose_private) == 0o700
    assert c.server.private_tightened is True
    assert mode(loose_private / "Registration Form (Responses).csv") == 0o664   # files: untouched


def test_writes_keep_private_folder_owner_only(run_manager, example_copy, loose_private):
    c = run_manager(example_copy)
    os.chmod(loose_private, 0o775)             # loosened again while the manager runs
    assert c.post("/api/upload?path=private/more.csv", body=b"a,b\n").status == 201
    assert mode(loose_private) == 0o700
    ef = files.EventFiles(example_copy)
    for action in (lambda: ef.write_text("private/x.json", "{}", private=True),
                   lambda: ef.write_text("private/deep/y.json", "{}", private=True),
                   lambda: ef.delete("private/more.csv", private=True)):
        os.chmod(loose_private, 0o775)
        action()
        assert mode(loose_private) == 0o700
    assert mode(loose_private / "deep") == 0o700


def test_a_write_creates_private_owner_only(example_copy):
    assert not (example_copy / "private").exists()
    files.EventFiles(example_copy).write_text("private/x.json", "{}", private=True)
    assert mode(example_copy / "private") == 0o700


def test_run_says_so_once(example_copy, loose_private, monkeypatch, capsys):
    monkeypatch.setattr(srv.ManagerServer, "serve_forever",
                        lambda self, poll_interval=0.5: (_ for _ in ()).throw(KeyboardInterrupt))
    srv.run(example_copy, open_browser=False)
    lines = [ln for ln in capsys.readouterr().out.splitlines() if "private/" in ln]
    assert len(lines) == 1 and "0700" in lines[0]
    srv.run(example_copy, open_browser=False)              # already tight: nothing to say
    assert not [ln for ln in capsys.readouterr().out.splitlines() if "private/" in ln]


def test_a_folder_of_another_user_is_left_alone(run_manager, example_copy, loose_private, monkeypatch):
    monkeypatch.setattr(os, "geteuid", lambda: os.stat(loose_private).st_uid + 1)
    c = run_manager(example_copy)
    assert mode(loose_private) == 0o775 and c.server.private_tightened is False
    files.EventFiles(example_copy).write_text("other.txt", "x")      # not under private/
    assert mode(loose_private) == 0o775


def test_a_symlinked_private_folder_is_left_alone(run_manager, example_copy, tmp_path):
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    os.chmod(elsewhere, 0o775)
    os.symlink(elsewhere, example_copy / "private")
    c = run_manager(example_copy)
    assert mode(elsewhere) == 0o775 and c.server.private_tightened is False
