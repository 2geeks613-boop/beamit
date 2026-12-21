"""Send/receive tests against a local HTTP server. Nothing leaves the machine."""

import gc
import http.server
import io
import os
import threading
import zipfile

import pytest

import beamit.client as client
from beamit import BeamIt, BeamItError
from beamit.cli import main

CODE = "abc123"


class FakeServer(http.server.ThreadingHTTPServer):
    """Just enough of the v0 API to upload to and download from."""

    body = b""
    ctype = "application/octet-stream"
    cdisp = ""
    claimed_length = None

    def __init__(self):
        super().__init__(("127.0.0.1", 0), Handler)
        self.requests = []
        self.uploaded = bytearray()


class Handler(http.server.BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def _reply(self, body, ctype="application/json", cdisp="", length=None):
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        if cdisp:
            self.send_header("Content-Disposition", cdisp)
        self.send_header("Content-Length", str(length or len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _handle(self):
        srv = self.server
        data = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        srv.requests.append(f"{self.command} {self.path}")
        if self.command == "POST":
            self._reply(b'{"data": "abc123"}')
        elif self.path.endswith("/start"):
            self._reply(srv.body, srv.ctype, srv.cdisp, srv.claimed_length)
        else:
            if self.path.endswith("/transfer"):
                srv.uploaded += data
            self._reply(b'{"data": "ok"}')

    do_GET = do_POST = do_PATCH = _handle


@pytest.fixture
def server(monkeypatch):
    srv = FakeServer()
    thread = threading.Thread(target=srv.serve_forever, args=(0.01,), daemon=True)
    thread.start()
    monkeypatch.setattr(client, "API_BASE", f"http://127.0.0.1:{srv.server_port}")
    monkeypatch.setattr(BeamIt, "wait_for_state", lambda *a: None)
    yield srv
    srv.shutdown()
    srv.server_close()


def make_zip(*entries):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for name, data in entries:
            zf.writestr(name, data)
    return buf.getvalue()


def receive(dest, **kwargs):
    return BeamIt().receive(CODE, str(dest), wait=False, **kwargs)


def names(folder):
    return sorted(os.listdir(folder))


# -- receiving -------------------------------------------------------------


def test_receive_single_file(server, tmp_path):
    server.body = os.urandom(3_000_000)
    server.cdisp = 'attachment; filename="a.bin"'
    assert receive(tmp_path) == [str(tmp_path / "a.bin")]
    assert (tmp_path / "a.bin").read_bytes() == server.body
    assert names(tmp_path) == ["a.bin"]


def test_receive_never_overwrites(server, tmp_path):
    (tmp_path / "f.txt").write_bytes(b"precious")
    server.body = b"new"
    server.cdisp = 'attachment; filename="f.txt"'
    assert receive(tmp_path) == [str(tmp_path / "f (1).txt")]
    assert receive(tmp_path) == [str(tmp_path / "f (2).txt")]
    assert (tmp_path / "f.txt").read_bytes() == b"precious"
    assert (tmp_path / "f (1).txt").read_bytes() == b"new"


def test_receive_raw_never_overwrites(server, tmp_path):
    server.body = b"x"
    receive(tmp_path, raw=True)
    receive(tmp_path, raw=True)
    assert names(tmp_path) == ["abc123 (1).bin", "abc123.bin"]


def test_receive_zip(server, tmp_path):
    (tmp_path / "d").mkdir()
    (tmp_path / "d" / "a.txt").write_bytes(b"precious")
    server.ctype = "application/zip"
    server.body = make_zip(("d/a.txt", b"new"), ("../../evil.txt", b"e"))
    receive(tmp_path)
    assert (tmp_path / "d" / "a.txt").read_bytes() == b"precious"
    assert (tmp_path / "d" / "a (1).txt").read_bytes() == b"new"
    assert names(tmp_path) == ["d", "evil.txt"]


def test_receive_html_file_is_not_mistaken_for_the_website(server, tmp_path):
    server.body = b"<!DOCTYPE html><p>mine</p>"
    server.cdisp = 'attachment; filename="page.html"'
    assert receive(tmp_path) == [str(tmp_path / "page.html")]


def test_receive_website_html_is_an_error(server, tmp_path):
    server.body = b"<!DOCTYPE html><p>JustBeamIt</p>"
    server.ctype = "text/html; charset=utf-8"
    with pytest.raises(BeamItError, match="website HTML"):
        receive(tmp_path)
    assert names(tmp_path) == []


def test_receive_truncated_download_is_an_error(server, tmp_path):
    server.body = b"half"
    server.claimed_length = 8
    with pytest.raises(BeamItError, match="4 of 8|interrupted"):
        receive(tmp_path)
    assert names(tmp_path) == []


def test_receive_corrupt_zip_leaves_nothing_behind(server, tmp_path):
    server.ctype = "application/zip"
    server.body = make_zip(("a.txt", b"hello world")).replace(b"hello", b"jello", 1)
    with pytest.raises(BeamItError, match="corrupt"):
        receive(tmp_path)
    assert names(tmp_path) == []


# -- sending ---------------------------------------------------------------


def write(path, data=b"x"):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return str(path)


def uploaded_zip(server):
    return zipfile.ZipFile(io.BytesIO(bytes(server.uploaded)))


def test_send_single_file(server, tmp_path, monkeypatch):
    monkeypatch.setattr(client, "CHUNK_SIZE", 1000)
    data = os.urandom(2500)
    assert BeamIt().send([write(tmp_path / "a.bin", data)]) == CODE
    assert bytes(server.uploaded) == data
    assert server.requests.count(f"PATCH /transfer/{CODE}/transfer") == 3
    assert server.requests[-1] == f"PATCH /transfer/{CODE}/stop"


def test_send_files_with_the_same_name(server, tmp_path):
    BeamIt().send([
        write(tmp_path / "x" / "n.txt", b"one"),
        write(tmp_path / "y" / "n.txt", b"two"),
        write(tmp_path / "z" / "n (1).txt", b"three"),
    ])
    with uploaded_zip(server) as zf:
        got = {n: zf.read(n) for n in zf.namelist()}
    assert got == {"n.txt": b"one", "n (2).txt": b"two", "n (1).txt": b"three"}


@pytest.mark.parametrize("arg, expected", [(".", "p/q/f"), ("..", "top/p/q/f")])
def test_send_dot_paths_use_the_real_folder_name(tmp_path, monkeypatch, arg, expected):
    write(tmp_path / "top" / "p" / "q" / "f")
    monkeypatch.chdir(tmp_path / "top" / "p")
    assert [arc for _, arc in client._expand_paths([arg])] == [expected]


def test_send_file_dated_before_1980(server, tmp_path):
    old = write(tmp_path / "d" / "old", b"old")
    write(tmp_path / "d" / "new", b"new")
    os.utime(old, (0, 0))
    BeamIt().send([str(tmp_path / "d")])
    with uploaded_zip(server) as zf:
        assert zf.read("d/old") == b"old"
        assert zf.read("d/new") == b"new"


def test_send_unreadable_file_fails_before_creating_a_transfer(
    server, tmp_path, monkeypatch
):
    write(tmp_path / "d" / "a")
    bad = write(tmp_path / "d" / "b")
    real_open = open

    def fake_open(path, *args, **kwargs):
        if path == bad:
            raise PermissionError(13, "Permission denied")
        return real_open(path, *args, **kwargs)

    monkeypatch.setattr(client, "open", fake_open, raising=False)
    with pytest.raises(BeamItError, match="Permission denied"):
        BeamIt().send([str(tmp_path / "d")])
    assert server.requests == []


@pytest.mark.skipif(not hasattr(os, "mkfifo"), reason="needs named pipes")
def test_send_rejects_a_named_pipe(server, tmp_path):
    os.mkfifo(tmp_path / "pipe")
    with pytest.raises(BeamItError, match="not a regular file"):
        BeamIt().send([str(tmp_path / "pipe")])


def test_failure_while_zipping_uploads_nothing(server, tmp_path):
    good = write(tmp_path / "a", b"a" * 1000)
    gone = write(tmp_path / "b")
    real_write = zipfile.ZipFile.write

    def write_then_fail(self, path, *args, **kwargs):
        if path == gone:
            raise OSError(5, "Input/output error")
        return real_write(self, path, *args, **kwargs)

    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(zipfile.ZipFile, "write", write_then_fail)
        with pytest.raises(BeamItError, match="error while zipping"):
            BeamIt().send([good, gone])
    gc.collect()  # the sink must not flush leftovers when it is destroyed
    assert server.uploaded == b""
    assert f"PATCH /transfer/{CODE}/stop" not in server.requests


# -- command line ----------------------------------------------------------


@pytest.mark.parametrize("before, after", [(["--script"], []), ([], ["--script"])])
def test_cli_flags_work_on_either_side(server, tmp_path, capsys, before, after):
    path = write(tmp_path / "a.txt")
    assert main([*before, "send", *after, path]) == 0
    out = capsys.readouterr()
    assert out.out == f"{CODE}\n"
    assert out.err == ""


def test_cli_send_prints_code_then_link(server, tmp_path, capsys):
    assert main(["-q", "send", write(tmp_path / "a.txt")]) == 0
    lines = capsys.readouterr().out.splitlines()
    assert lines[:2] == [CODE, f"https://justbeamit.com/{CODE}"]


@pytest.mark.parametrize("code", ["abc 123", "", "../x"])
@pytest.mark.parametrize("command", ["info", "receive"])
def test_cli_invalid_transfer_id(server, capsys, command, code):
    assert main([command, code]) == 1
    assert "invalid transfer ID" in capsys.readouterr().err
    assert server.requests == []
