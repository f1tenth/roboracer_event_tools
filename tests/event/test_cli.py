"""The command line: every command exists, stubs fail clearly, the toolkit is not written to."""

from __future__ import annotations

import pytest

from event_tools import cli


def run(capsys, *args):
    status = cli.main([str(a) for a in args])
    out, err = capsys.readouterr()
    return status, out, err


def test_help_lists_every_command(capsys):
    with pytest.raises(SystemExit) as info:
        cli.main(["--help"])
    assert info.value.code == 0
    out = capsys.readouterr().out
    for command in ("new", "convert", "manage", "build", "serve", "check", "bracket", "banner"):
        assert f"    {command}" in out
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


@pytest.mark.parametrize("args, package", [
    (["manage"], "WP4"),
    (["serve"], "WP2"),
    (["bracket", "sheet"], "WP3"),
    (["bracket", "freeze"], "WP3"),
    (["bracket", "export"], "WP3"),
    (["banner"], "WP6"),
])
def test_unwritten_commands_fail_clearly(capsys, example_copy, args, package):
    status, out, err = run(capsys, *args, example_copy)
    assert status == 2
    assert out == ""
    assert len(err.strip().splitlines()) == 1
    assert package in err and err.startswith(f"event-tools {' '.join(args)}: ")


def test_build_stub_into_a_folder(capsys, example_dir, tmp_path):
    before = sorted(p.name for p in example_dir.iterdir())
    status, out, _ = run(capsys, "build", example_dir, "--out", tmp_path / "site")
    assert status == 0
    assert (tmp_path / "site" / "index.html").read_text().count("\n") == 1
    assert "Roboracer IROS 2026" in (tmp_path / "site" / "index.html").read_text()
    assert sorted(p.name for p in example_dir.iterdir()) == before, "the example is not written to"
    status, out, _ = run(capsys, "build", example_dir, "--out", tmp_path / "site")
    assert "0 written" in out and "1 unchanged" in out


def test_build_stub_default_output(capsys, starter_copy):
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


def test_bad_logo_scale_is_a_usage_error(capsys, example_copy):
    with pytest.raises(SystemExit) as info:
        cli.main(["banner", str(example_copy), "--logo-scale", "-1"])
    assert info.value.code == 2
