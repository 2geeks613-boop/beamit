"""Offline smoke tests: imports, manifest serialisation, CLI parsing."""

import json

import pytest

from beamit import BeamIt, BeamItError, FileEntry, __version__
from beamit.cli import main


def test_version():
    assert __version__ == "0.1.0"


def test_file_entry_manifest():
    e = FileEntry(name="a.txt", path="/a.txt", size=3, type="text/plain")
    assert e.to_manifest() == {
        "name": "a.txt",
        "path": "/a.txt",
        "size": 3,
        "type": "text/plain",
    }


def test_cli_requires_subcommand(capsys):
    with pytest.raises(SystemExit):
        main([])


def test_cli_info_parses(monkeypatch, capsys):
    def fake_manifest(code):
        return {"status": "WAITING", "files": [{"name": "a.txt", "size": 3, "type": "text/plain"}]}

    monkeypatch.setattr("beamit.cli.get_manifest", fake_manifest)
    rc = main(["info", "abc123"])
    assert rc == 0
    out = capsys.readouterr().out
    assert "status: WAITING" in out
    assert "a.txt" in out


def test_send_no_files():
    b = BeamIt()
    with pytest.raises(BeamItError):
        b.send([])
