"""The command line: every command exists, the toolkit is not written to."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from event_tools import cli
from event_tools.event import load
from event_tools.site import build as build_mod


def run(capsys, *args):
    status = cli.main([str(a) for a in args])
    out, err = capsys.readouterr()
    return status, out, err


def test_help_lists_every_command(capsys):
    with pytest.raises(SystemExit) as info:
        cli.main(["--help"])
    assert info.value.code == 0
    out = capsys.readouterr().out
    for command in ("new", "convert", "manage", "build", "serve", "check", "bracket"):
        assert f"    {command}" in out
    # The banner composer is gone (docs/design.md, "The brand layer").
    assert "banner" not in out
    with pytest.raises(SystemExit):
        cli.main(["bracket", "--help"])
    out = capsys.readouterr().out
    for command in ("sheet", "freeze", "export"):
        assert f"    {command}" in out


def test_check(capsys, example_dir, starter_copy):
    status, out, _ = run(capsys, "check", example_dir)
    assert status == 0 and "no problems found" in out
    (starter_copy / "event.json").write_text('{"made_up": 1}')
    status, out, _ = run(capsys, "check", starter_copy)
    assert status == 1
    assert "error   event.json: made_up: unknown key" in out


def test_check_defaults_to_the_current_folder(capsys, example_dir, monkeypatch):
    monkeypatch.chdir(example_dir)
    status, out, _ = run(capsys, "check")
    assert status == 0 and "no problems found" in out


def test_banner_is_not_a_command(capsys, example_copy):
    with pytest.raises(SystemExit) as info:
        cli.main(["banner", str(example_copy)])
    assert info.value.code == 2
    assert "invalid choice: 'banner'" in capsys.readouterr().err


def test_build_into_a_folder(capsys, example_dir, tmp_path):
    before = sorted(p.name for p in example_dir.iterdir())
    status, out, _ = run(capsys, "build", example_dir, "--out", tmp_path / "site")
    assert status == 0
    assert "RoboRacer IROS 2026" in (tmp_path / "site" / "index.html").read_text()
    assert sorted(p.name for p in example_dir.iterdir()) == before, "the example is not written to"
    status, out, _ = run(capsys, "build", example_dir, "--out", tmp_path / "site")
    assert "0 written" in out


def test_build_default_output(capsys, starter_copy):
    status, _, _ = run(capsys, "build", starter_copy)
    assert status == 0 and (starter_copy / "docs" / "index.html").is_file()


def test_new_and_convert(capsys, tmp_path):
    status, out, _ = run(capsys, "new", tmp_path / "ev")
    assert status == 0 and (tmp_path / "ev" / "event.json").is_file()
    status, _, err = run(capsys, "new", tmp_path / "ev")
    assert status == 1 and "not empty" in err
    status, _, err = run(capsys, "new", tmp_path / "ev2", "--from", "nope")
    assert status == 1 and "no example named" in err
    status, _, err = run(capsys, "convert", tmp_path / "missing.json", tmp_path / "out")
    assert status == 1 and "not found" in err


def test_errors_are_one_line(capsys, tmp_path):
    status, out, err = run(capsys, "build", tmp_path)
    assert status == 1 and "not an event folder" in err and len(err.strip().splitlines()) == 1



# ---------------------------------------------------------------------------
# The toolkit is never written to by using it
# ---------------------------------------------------------------------------

POINTER = "event-tools new my-event --from iros2026"


def _snapshot(folder: Path) -> dict:
    """Relative path -> (is a folder, size, modification time) of everything under folder."""
    return {p.relative_to(folder).as_posix(): (p.is_dir(), p.stat().st_size, p.stat().st_mtime_ns)
            for p in folder.rglob("*")}


@pytest.fixture
def fake_toolkit(tmp_path, monkeypatch):
    """A stand-in toolkit in tmp_path, with copies of the starter and of the example. The
    commands take it for the toolkit, so a refusal that failed could only ever write into
    the temporary folder, never into the repository."""
    root = tmp_path / "toolkit"
    shutil.copytree(load.starter_dir(), root / "starter")
    shutil.copytree(load.examples_dir() / "iros2026", root / "examples" / "iros2026",
                    ignore=shutil.ignore_patterns("docs", "private", "__pycache__"))
    monkeypatch.setattr(load, "toolkit_root", lambda: root)
    monkeypatch.setattr(build_mod, "toolkit_root", lambda: root)
    return root


@pytest.mark.parametrize("args", [
    ("new", "{toolkit}/examples/mine"),
    ("new", "{toolkit}/mine", "--from", "iros2026"),
    ("convert", "{old}", "{toolkit}/examples/converted"),
    ("build", "{example}"),
    ("bracket", "sheet", "{example}"),
    ("bracket", "sheet", "{copy}", "--out", "{toolkit}/sheet.xlsx"),
    ("bracket", "freeze", "{example}"),
    ("bracket", "export", "{copy}", "--out", "{toolkit}/bracket.html"),
])
def test_commands_that_write_refuse_the_toolkit(capsys, tmp_path, fake_toolkit, args):
    old = tmp_path / "old"
    old.mkdir()
    (old / "event_config.json").write_text("{}")
    example = fake_toolkit / "examples" / "iros2026"
    copy = Path(shutil.copytree(example, tmp_path / "copy"))
    names = {"toolkit": fake_toolkit, "example": example, "old": old, "copy": copy}
    before = _snapshot(fake_toolkit)
    status, out, err = run(capsys, *(a.format(**names) for a in args))
    assert status == 1, out + err
    assert "inside the toolkit" in err and POINTER in err, err
    assert len(err.strip().splitlines()) == 1
    assert _snapshot(fake_toolkit) == before


def test_export_refuses_its_default_output_inside_the_toolkit(capsys, tmp_path, fake_toolkit,
                                                              monkeypatch):
    copy = shutil.copytree(fake_toolkit / "examples" / "iros2026", tmp_path / "copy")
    before = _snapshot(fake_toolkit)
    monkeypatch.chdir(fake_toolkit / "examples")
    status, _, err = run(capsys, "bracket", "export", copy)
    assert status == 1 and POINTER in err
    assert _snapshot(fake_toolkit) == before
    monkeypatch.chdir(tmp_path)
    status, _, _ = run(capsys, "bracket", "export", copy)
    assert status == 0 and (tmp_path / "bracket.html").is_file()


def test_the_event_manager_refuses_the_toolkit(tmp_path, fake_toolkit):
    from event_tools.manager.server import create_server
    example = fake_toolkit / "examples" / "iros2026"
    before = _snapshot(fake_toolkit)
    with pytest.raises(ValueError, match="inside the toolkit") as info:
        server, _ = create_server(example)
        server.server_close()          # reached only when the refusal is missing
    assert POINTER in str(info.value)
    assert _snapshot(fake_toolkit) == before
    server, _ = create_server(shutil.copytree(example, tmp_path / "copy"))
    server.server_close()


def test_commands_that_only_read_work_on_the_example_in_place(capsys, tmp_path, example_dir,
                                                              monkeypatch):
    before = _snapshot(example_dir)
    assert run(capsys, "check", example_dir)[0] == 0
    assert run(capsys, "build", example_dir, "--out", tmp_path / "site")[0] == 0
    assert run(capsys, "bracket", "export", example_dir, "--out", tmp_path / "bracket.html")[0] == 0

    class Stop(Exception):
        pass

    def no_server(*args, **kwargs):
        raise Stop                     # serve has built its preview; stop before it listens

    monkeypatch.setattr(build_mod, "ThreadingHTTPServer", no_server)
    monkeypatch.setattr(build_mod.tempfile, "tempdir", str(tmp_path))
    with pytest.raises(Stop):
        build_mod.serve(example_dir, port=0, open_browser=False)
    assert _snapshot(example_dir) == before
