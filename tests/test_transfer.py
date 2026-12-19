"""Send/receive tests against a local HTTP server. Nothing leaves the machine."""

import http.server
import io
import os
import threading
import zipfile

import pytest

import beamit.client as client
from beamit import BeamIt, BeamItError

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
