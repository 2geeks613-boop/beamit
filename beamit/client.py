"""The BeamIt client: sender and receiver flows for the v0 API."""

from __future__ import annotations

import http.client
import io
import json
import mimetypes
import os
import re
import shutil
import sys
import time
import urllib.error
import urllib.request
import zipfile
import zlib
from dataclasses import dataclass
from typing import BinaryIO, Callable, Iterable, Optional

from .constants import (
    API_BASE,
    DEFAULT_TIMEOUT,
    ORIGIN,
    REFERER,
    USER_AGENT,
    WAIT_TIMEOUT,
)
from .websocket import WebSocket, WebSocketError

ProgressCallback = Callable[[float], None]
# Evaluated at import time, so this can't use `float | None` on Python 3.9.
ProgressDetailCallback = Callable[[float, int, int, Optional[float]], None]

# JustBeamIt's browser client uploads in 10 MiB chunks (Cloudflare rejects
# larger request bodies). We match that exactly.
CHUNK_SIZE = 10 * 1024 * 1024

# Block size for copying downloads to disk.
COPY_SIZE = 1024 * 1024

# File extensions that are already compressed; deflating them wastes CPU for
# no size benefit. The browser client does the same (STORE for these).
_INCOMPRESSIBLE_EXTS = frozenset(
    {
        ".7z", ".avi", ".bz2", ".docx", ".flac", ".gif", ".gz", ".heic",
        ".jpeg", ".jpg", ".m4a", ".m4v", ".mkv", ".mov", ".mp3", ".mp4",
        ".odp", ".ods", ".odt", ".ogg", ".opus", ".png", ".pptx", ".rar",
        ".webm", ".webp", ".xlsx", ".xz", ".zip",
    }
)


def _compression_for(path: str) -> int:
    ext = os.path.splitext(path)[1].lower()
    if ext in _INCOMPRESSIBLE_EXTS:
        return zipfile.ZIP_STORED
    return zipfile.ZIP_DEFLATED


class BeamItError(RuntimeError):
    """Raised when the API returns an unexpected response."""


def _log(msg: str) -> None:
    print(f"[beamit] {msg}", file=sys.stderr, flush=True)


@dataclass
class FileEntry:
    name: str
    path: str
    size: int
    type: str

    def to_manifest(self) -> dict:
        return {"name": self.name, "path": self.path, "size": self.size, "type": self.type}


def _request(
    method: str,
    path: str,
    *,
    body: bytes | None = None,
    content_type: str | None = None,
) -> urllib.request.Request:
    url = f"{API_BASE}{path}"
    headers = {
        "Origin": ORIGIN,
        "Referer": REFERER,
        "User-Agent": USER_AGENT,
        "Accept": "*/*",
        "Accept-Language": "en-GB,en;q=0.9",
    }
    if content_type is not None:
        headers["Content-Type"] = content_type
    return urllib.request.Request(url, data=body, method=method, headers=headers)


def _json_call(
    method: str,
    path: str,
    *,
    body: bytes | None = None,
    content_type: str | None = None,
    timeout: int = DEFAULT_TIMEOUT,
):
    req = _request(method, path, body=body, content_type=content_type)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read()
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", "replace")
        raise BeamItError(f"{method} {path} -> HTTP {exc.code}: {detail}") from exc
    except urllib.error.URLError as exc:
        raise BeamItError(f"{method} {path} -> {exc.reason}") from exc
    except (TimeoutError, http.client.HTTPException) as exc:
        raise BeamItError(f"{method} {path} -> {exc!r}") from exc

    if not raw:
        return None
    try:
        payload = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise BeamItError(f"{method} {path} -> non-JSON response: {raw[:200]!r}") from exc
    return payload.get("data")


def _entry_for(path: str, *, arcname: str | None = None) -> FileEntry:
    """Build a manifest entry for a local file.

    `arcname` is the path the file should appear as inside the transfer
    (e.g. "test/tmp.txt" for a file inside a folder called "test"). It is
    used verbatim for both the manifest `path` (prefixed with "/") and the
    ZIP entry name, matching what the browser sends.
    """
    rel = arcname or os.path.basename(path)
    name = os.path.basename(rel)
    try:
        size = os.path.getsize(path)
    except OSError as exc:
        raise BeamItError(f"cannot stat {path}: {exc.strerror or exc}") from exc
    mime, _ = mimetypes.guess_type(name)
    return FileEntry(
        name=name,
        path=f"/{rel}",
        size=size,
        type=mime or "application/octet-stream",
    )


def _expand_paths(paths: list[str]) -> list[tuple[str, str]]:
    """Expand directories into (local_path, arcname) pairs.

    A file passed directly keeps its basename as the arcname. A directory
    passed directly is walked recursively; each contained file's arcname is
    "<dirname>/<relative path within dir>", matching the browser's behaviour
    when a folder is dropped onto justbeamit.com.
    """
    pairs: list[tuple[str, str]] = []
    for p in paths:
        if not os.path.lexists(p):
            raise BeamItError(f"no such file or directory: {p}")
        if os.path.islink(p) and not os.path.exists(p):
            raise BeamItError(f"broken symbolic link: {p}")
        if os.path.isdir(p):
            # abspath so that "." and ".." become the folder's real name.
            base = os.path.basename(os.path.abspath(p))

            def _onerror(exc: OSError) -> None:
                raise BeamItError(
                    f"cannot read directory {exc.filename}: {exc.strerror or exc}"
                ) from exc

            for root, _dirs, files in os.walk(p, onerror=_onerror):
                for fname in files:
                    full = os.path.join(root, fname)
                    rel = os.path.relpath(full, p)
                    arcname = os.path.join(base, rel).replace(os.sep, "/")
                    pairs.append((full, arcname))
        else:
            pairs.append((p, os.path.basename(p)))

    # Two inputs can share a name (x/n.txt and y/n.txt). Number the repeats so
    # that the receiver doesn't lose one of them.
    taken = {arcname for _, arcname in pairs}
    seen: set[str] = set()
    unique: list[tuple[str, str]] = []
    for local, arcname in pairs:
        name = arcname
        n = 0
        while name in seen or (n and name in taken):
            n += 1
            name = _numbered(arcname, n)
        seen.add(name)
        unique.append((local, name))
    return unique


def _check_readable(path: str) -> None:
    if os.path.exists(path) and not os.path.isfile(path):
        # Opening a pipe or device could block forever.
        raise BeamItError(f"not a regular file: {path}")
    try:
        with open(path, "rb"):
            pass
    except OSError as exc:
        raise BeamItError(f"cannot open {path}: {exc.strerror or exc}") from exc


class _ChunkedSink(io.RawIOBase):
    """A write-only sink that emits fixed-size chunks to a callback.

    `zipfile` writes into this as if it were a file. We buffer the bytes and
    hand out exactly `chunk_size` blocks via `on_chunk`. Because `write()`
    blocks until a full chunk is available, zipping is naturally throttled
    to the speed of the consumer (the uploader), so compression and network
    transfer overlap instead of running back-to-back.
    """

    def __init__(self, chunk_size: int, on_chunk: Callable[[bytes], None]) -> None:
        super().__init__()
        self._chunk_size = chunk_size
        self._on_chunk = on_chunk
        self._buf = bytearray()
        self.total_written = 0
        self._aborted = False

    def writable(self) -> bool:
        return True

    def write(self, b) -> int:  # type: ignore[override]
        if self.closed:
            raise ValueError("write to closed sink")
        mv = memoryview(b)
        if self._aborted:
            return len(mv)
        self._buf.extend(mv)
        self.total_written += len(mv)
        while len(self._buf) >= self._chunk_size:
            chunk = bytes(self._buf[: self._chunk_size])
            del self._buf[: self._chunk_size]
            self._on_chunk(chunk)
        return len(mv)

    def abort(self) -> None:
        """Drop buffered data and ignore later writes.

        After a failure, `zipfile` still writes a central directory and
        closing the sink emits the remainder, which would upload a broken
        archive.
        """
        self._aborted = True
        self._buf.clear()

    def flush(self) -> None:
        # No-op: zipfile calls flush() between entries and before writing the
        # central directory. Emitting here would truncate the archive. The
        # trailing partial chunk is emitted in close() instead.
        pass

    def close(self) -> None:
        if not self.closed:
            if self._buf:
                chunk = bytes(self._buf)
                self._buf.clear()
                self._on_chunk(chunk)
            super().close()


def _numbered(path: str, n: int) -> str:
    """Return "name (n).ext" for "name.ext"."""
    stem, ext = os.path.splitext(path)
    return f"{stem} ({n}){ext}"


def _create_unique(path: str) -> str:
    """Create an empty file at `path`, or at a numbered variant if it's taken.

    Returns the path created. Exclusive creation means an existing file (or
    symlink) is never clobbered, even if it appears at the last moment.
    """
    candidate = path
    n = 0
    while True:
        try:
            with open(candidate, "xb"):
                return candidate
        except FileExistsError:
            n += 1
            candidate = _numbered(path, n)


def _filename_from_disposition(cdisp: str, fallback: str) -> str:
    """Extract the filename from a Content-Disposition header value.

    HTTP headers are decoded as Latin-1 by urllib, but JustBeamIt sends the
    filename as raw UTF-8 bytes. Re-encode as Latin-1 and decode as UTF-8 to
    recover the original name.
    """
    marker = "filename="
    idx = cdisp.find(marker)
    if idx == -1:
        return fallback
    name = cdisp[idx + len(marker):].strip()
    if name.startswith('"') and name.endswith('"'):
        name = name[1:-1]
    try:
        name = name.encode("latin-1").decode("utf-8")
    except (UnicodeEncodeError, UnicodeDecodeError):
        pass
    return os.path.basename(name) or fallback


def _check_code(code: str) -> str:
    """Return `code` without surrounding spaces, or raise if it can't be an ID."""
    code = code.strip()
    if not re.fullmatch(r"[A-Za-z0-9_-]+", code):
        raise BeamItError(
            f"invalid transfer ID: {code!r} (expected 6 characters, like abc123)"
        )
    return code


def get_manifest(code: str) -> dict:
    """Fetch the manifest for a transfer. Returns the raw `data` dict."""
    code = _check_code(code)
    url = f"{API_BASE}/transfer/{code}"
    headers = {
        "Referer": f"{ORIGIN}/{code}",
        "User-Agent": USER_AGENT,
        "Accept": "*/*",
        "Accept-Language": "en-GB,en;q=0.9",
    }
    req = urllib.request.Request(url, method="GET", headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=DEFAULT_TIMEOUT) as resp:
            raw = resp.read()
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", "replace")
        raise BeamItError(
            f"GET /transfer/{code} -> HTTP {exc.code}: {detail}"
        ) from exc
    except urllib.error.URLError as exc:
        raise BeamItError(f"GET /transfer/{code} -> {exc.reason}") from exc
    except (OSError, http.client.HTTPException) as exc:
        raise BeamItError(f"GET /transfer/{code} -> {exc!r}") from exc
    try:
        payload = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise BeamItError(
            f"GET /transfer/{code} -> non-JSON response: {raw[:200]!r}"
        ) from exc
    data = payload.get("data")
    if not isinstance(data, dict):
        raise BeamItError(f"unexpected manifest response: {data!r}")
    if data.get("error"):
        raise BeamItError(f"transfer error: {data['error']}")
    return data


class BeamIt:
    """Client for the JustBeamIt v0 transfer API."""

    def __init__(self, *, verbose: bool = False) -> None:
        self.verbose = verbose

    def _log(self, msg: str) -> None:
        if self.verbose:
            _log(msg)

    # -- sender ------------------------------------------------------------

    def create(self) -> str:
        """Create a new transfer and return its 6-character code."""
        self._log("POST /transfer")
        code = _json_call("POST", "/transfer", body=b"", content_type="text/plain")
        if not isinstance(code, str) or len(code) != 6:
            raise BeamItError(f"unexpected transfer code: {code!r}")
        return code

    def wait_for_state(self, code: str, target: str) -> None:
        """Open the /wait WebSocket and block until it pushes `target`."""
        url = f"wss://api.justbeamit.com/v0/transfer/{code}/wait"
        self._log(f"opening websocket {url} (waiting for {target})")
        try:
            with WebSocket(url) as ws:
                while True:
                    raw = ws.recv_text()
                    self._log(f"/wait pushed: {raw!r}")
                    try:
                        state = json.loads(raw).get("data")
                    except json.JSONDecodeError as exc:
                        raise BeamItError(f"unexpected /wait frame: {raw!r}") from exc
                    if state == target:
                        return
                    if state in ("SYNC_TRANSFER", "START_TRANSFER"):
                        continue
                    raise BeamItError(f"unexpected /wait state: {state!r}")
        except WebSocketError as exc:
            raise BeamItError(str(exc)) from exc

    def send_manifest(self, code: str, files: Iterable[FileEntry]) -> None:
        manifest = {"files": [f.to_manifest() for f in files]}
        body = json.dumps(manifest).encode("utf-8")
        self._log(f"PATCH /transfer/{code}/sync ({len(body)} bytes)")
        result = _json_call(
            "PATCH",
            f"/transfer/{code}/sync",
            body=body,
            content_type="text/plain;charset=UTF-8",
        )
        if result != "ok":
            raise BeamItError(f"unexpected /sync response: {result!r}")

    def _upload_chunk(self, code: str, chunk: bytes, label: str, sent: int, size: int) -> None:
        """PATCH a single chunk of bytes to /transfer."""
        url = f"{API_BASE}/transfer/{code}/transfer"
        headers = {
            "Origin": ORIGIN,
            "Referer": REFERER,
            "User-Agent": USER_AGENT,
            "Accept": "*/*",
            "Accept-Language": "en-GB,en;q=0.9",
            "Content-Type": "application/octet-stream",
            "Content-Length": str(len(chunk)),
            # Force a fresh TCP connection per chunk. Cloudflare (or the
            # origin) appears to cap total bytes per connection at ~200 MiB,
            # which kills long uploads that reuse keep-alive.
            "Connection": "close",
        }
        req = urllib.request.Request(url, data=chunk, method="PATCH", headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=WAIT_TIMEOUT) as resp:
                raw = resp.read()
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", "replace")
            raise BeamItError(
                f"PATCH /transfer/{code}/transfer ({label}) -> "
                f"HTTP {exc.code}: {detail}"
            ) from exc
        except (BrokenPipeError, ConnectionResetError) as exc:
            raise BeamItError(
                f"PATCH /transfer/{code}/transfer ({label}) -> connection "
                f"closed mid-upload (sent {sent}/{size} bytes): {exc}"
            ) from exc
        except urllib.error.URLError as exc:
            raise BeamItError(
                f"PATCH /transfer/{code}/transfer ({label}) -> {exc.reason}"
            ) from exc

        if not raw:
            raise BeamItError(
                f"unexpected /transfer response ({label}): empty body"
            )
        try:
            result = json.loads(raw).get("data")
        except json.JSONDecodeError as exc:
            raise BeamItError(
                f"unexpected /transfer response ({label}): {raw[:200]!r}"
            ) from exc
        if result != "ok":
            raise BeamItError(
                f"unexpected /transfer response ({label}): {result!r}"
            )

    def _stream_file(
        self,
        code: str,
        path: str,
        label: str,
        on_progress: ProgressCallback | None = None,
        on_progress_detail: ProgressDetailCallback | None = None,
    ) -> None:
        size = os.path.getsize(path)
        self._log(f"uploading {label} ({size} bytes)")

        if size == 0:
            # Nothing to upload; the manifest already declares a 0-byte file.
            if on_progress is not None:
                on_progress(100.0)
            if on_progress_detail is not None:
                on_progress_detail(100.0, 0, 0, 0.0)
            return

        sent = 0
        started = time.monotonic()
        try:
            fh = open(path, "rb")
        except OSError as exc:
            raise BeamItError(
                f"cannot open {path}: {exc.strerror or exc}"
            ) from exc
        with fh:
            while True:
                chunk = fh.read(CHUNK_SIZE)
                if not chunk:
                    break
                self._upload_chunk(code, chunk, label, sent, size)
                sent += len(chunk)
                self._log(f"  chunk sent: {sent}/{size} bytes")
                pct = 100.0 * sent / size
                eta: float | None = None
                elapsed = time.monotonic() - started
                if sent > 0 and elapsed > 0 and sent < size:
                    rate = sent / elapsed
                    if rate > 0:
                        eta = (size - sent) / rate
                if on_progress is not None:
                    on_progress(pct)
                if on_progress_detail is not None:
                    on_progress_detail(pct, sent, size, eta)

        if on_progress is not None:
            on_progress(100.0)
        if on_progress_detail is not None:
            on_progress_detail(100.0, size, size, 0.0)
        self._log(f"finished {label}")

    def _stream_zip(
        self,
        code: str,
        pairs: list[tuple[str, str]],
        on_progress: ProgressCallback | None = None,
        on_progress_detail: ProgressDetailCallback | None = None,
    ) -> int:
        """Zip `pairs` and upload the archive as it is produced.

        Returns the total number of bytes uploaded (the compressed size).

        Compression and upload overlap: `zipfile` writes into a `_ChunkedSink`
        which blocks until each 10 MiB chunk has been PATCHed to the server.
        Progress is reported against the sum of the input file sizes, which is
        a close (usually slight over-) estimate of the final ZIP size.
        """
        label = f"zip ({len(pairs)} files)"
        est_total = sum(os.path.getsize(p) for p, _ in pairs) or 1
        sent = 0
        started = time.monotonic()

        def on_chunk(chunk: bytes) -> None:
            nonlocal sent
            self._upload_chunk(code, chunk, label, sent, est_total)
            sent += len(chunk)
            self._log(f"  chunk sent: {sent} bytes (est total {est_total})")
            pct = min(100.0, 100.0 * sent / est_total)
            eta: float | None = None
            elapsed = time.monotonic() - started
            if sent > 0 and elapsed > 0 and sent < est_total:
                rate = sent / elapsed
                if rate > 0:
                    eta = (est_total - sent) / rate
            if on_progress is not None:
                on_progress(pct)
            if on_progress_detail is not None:
                on_progress_detail(pct, sent, est_total, eta)

        sink = _ChunkedSink(CHUNK_SIZE, on_chunk)
        total = len(pairs)
        try:
            # strict_timestamps=False clamps dates ZIP can't represent (before
            # 1980 or after 2107) instead of raising.
            with zipfile.ZipFile(sink, "w", strict_timestamps=False) as zf:
                for i, (path, arcname) in enumerate(pairs, 1):
                    size = os.path.getsize(path)
                    method = _compression_for(path)
                    kind = "store" if method == zipfile.ZIP_STORED else "deflate"
                    self._log(f"zipping {i}/{total}: {arcname} ({size} bytes, {kind})")
                    try:
                        zf.write(path, arcname=arcname, compress_type=method)
                    except BaseException:
                        sink.abort()
                        raise
        except zipfile.LargeZipFile as exc:
            raise BeamItError(
                "transfer too large for a ZIP archive (ZIP64 required)"
            ) from exc
        except OSError as exc:
            raise BeamItError(
                f"error while zipping: {exc.strerror or exc}"
            ) from exc
        # zipfile does NOT close the underlying file object, so emit the
        # trailing partial chunk ourselves.
        sink.close()
        self._log(f"finished {label}: {sent} bytes uploaded")

        if on_progress is not None:
            on_progress(100.0)
        if on_progress_detail is not None:
            on_progress_detail(100.0, sent, sent, 0.0)
        return sent

    def stop(self, code: str) -> None:
        self._log(f"PATCH /transfer/{code}/stop")
        result = _json_call("PATCH", f"/transfer/{code}/stop")
        if result != "ok":
            raise BeamItError(f"unexpected /stop response: {result!r}")

    def send(
        self,
        paths: list[str],
        *,
        on_code: Callable[[str], None] | None = None,
        on_progress: ProgressCallback | None = None,
        on_progress_detail: ProgressDetailCallback | None = None,
        on_summary: Callable[[int, int], None] | None = None,
    ) -> str:
        """Run the full sender flow for the given local files. Returns the code.

        If `on_summary` is given, it is called once with
        `(input_bytes, uploaded_bytes)` after the upload completes:
        `input_bytes` is the sum of the input file sizes, and
        `uploaded_bytes` is the number of bytes actually sent over the wire
        (the compressed size for multi-file transfers, or the file size for
        single-file transfers).
        """
        if not paths:
            raise BeamItError("no files to send")

        pairs = _expand_paths(paths)
        if not pairs:
            raise BeamItError("no files to send")

        self._log(f"preparing {len(pairs)} file(s)")
        # Find unreadable files now, not after the receiver has connected.
        for local, _ in pairs:
            _check_readable(local)
        entries = [_entry_for(local, arcname=arc) for local, arc in pairs]
        for e in entries:
            self._log(f"  manifest entry: {e.path} ({e.size} bytes, {e.type})")

        self._log("step 1/4: creating transfer")
        code = self.create()
        self._log(f"transfer created: {code}")
        if on_code is not None:
            on_code(code)

        self._log("step 2/4: waiting for receiver to sync (SYNC_TRANSFER)")
        self.wait_for_state(code, "SYNC_TRANSFER")
        self._log("receiver synced; sending manifest")
        self.send_manifest(code, entries)
        self._log("manifest sent; waiting for receiver to start (START_TRANSFER)")
        self.wait_for_state(code, "START_TRANSFER")

        self._log("step 3/4: receiver ready; sending file data")
        input_bytes = sum(os.path.getsize(p) for p, _ in pairs)
        if len(pairs) == 1:
            local, arc = pairs[0]
            self._stream_file(code, local, arc, on_progress, on_progress_detail)
            uploaded_bytes = os.path.getsize(local)
        else:
            uploaded_bytes = self._stream_zip(code, pairs, on_progress, on_progress_detail)
        if on_summary is not None:
            on_summary(input_bytes, uploaded_bytes)
        self._log("step 4/4: file data sent; stopping transfer")
        self.stop(code)
        self._log("transfer stopped")
        return code

    # -- receiver ----------------------------------------------------------

    def _download_to(self, code: str, out: BinaryIO) -> tuple[str, str]:
        """Stream the transfer into `out`.

        Returns the (Content-Type, Content-Disposition) header values.
        """
        self._log(f"GET /transfer/{code}/start")
        url = f"{API_BASE}/transfer/{code}/start"
        headers = {
            "Referer": f"{ORIGIN}/{code}",
            "User-Agent": USER_AGENT,
            "Accept": (
                "text/html,application/xhtml+xml,application/xml;q=0.9,"
                "image/jxl,image/avif,image/webp,image/apng,*/*;q=0.8,"
                "application/signed-exchange;v=b3;q=0.7"
            ),
            "Accept-Language": "en-GB,en;q=0.9",
            "Upgrade-Insecure-Requests": "1",
        }
        req = urllib.request.Request(url, method="GET", headers=headers)
        where = f"GET /transfer/{code}/start"
        try:
            resp = urllib.request.urlopen(req, timeout=WAIT_TIMEOUT)
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", "replace")
            raise BeamItError(f"{where} -> HTTP {exc.code}: {detail}") from exc
        except urllib.error.URLError as exc:
            raise BeamItError(f"{where} -> {exc.reason}") from exc
        except (OSError, http.client.HTTPException) as exc:
            raise BeamItError(f"{where} -> {exc!r}") from exc

        received = 0
        with resp:
            ctype = resp.headers.get("Content-Type", "")
            cdisp = resp.headers.get("Content-Disposition", "")
            length = resp.headers.get("Content-Length")
            while True:
                try:
                    block = resp.read(COPY_SIZE)
                except (OSError, http.client.HTTPException) as exc:
                    raise BeamItError(
                        f"{where} -> download interrupted after "
                        f"{received} bytes: {exc!r}"
                    ) from exc
                if not block:
                    break
                out.write(block)
                received += len(block)
        # Sized reads don't raise on an early disconnect, so check ourselves.
        if length is not None and length.isdigit() and received < int(length):
            raise BeamItError(
                f"{where} -> download incomplete: got {received} of {length} bytes"
            )
        self._log(
            f"downloaded {received} bytes "
            f"(Content-Type={ctype!r}, Content-Disposition={cdisp!r})"
        )
        return ctype, cdisp

    def _wait_for_start(self, code: str, *, timeout: float = WAIT_TIMEOUT) -> None:
        """Wait until the sender has published a manifest for this transfer."""
        deadline = time.time() + timeout
        while time.time() < deadline:
            self._log(f"receiver: GET /transfer/{code} (poll manifest)")
            try:
                manifest = get_manifest(code)
            except BeamItError as exc:
                msg = str(exc)
                if "stream initialized" in msg:
                    self._log("receiver: stream already initialized; proceeding to /start")
                    return
                if "FAILURE" in msg:
                    raise BeamItError(
                        f"transfer {code} failed before the receiver was ready"
                    ) from exc
                raise
            status = manifest.get("status")
            files = manifest.get("files") or []
            self._log(f"receiver: manifest status={status!r} files={len(files)}")
            if status in ("FAILURE", "STOPPED", "EXPIRED"):
                raise BeamItError(f"transfer is {status}")
            if files:
                return
            time.sleep(1.0)
        raise BeamItError("timed out waiting for sender to publish manifest")

    def receive(
        self,
        code: str,
        dest_dir: str,
        *,
        raw: bool = False,
        wait: bool = True,
        on_progress: ProgressCallback | None = None,
    ) -> list[str]:
        """Download the transfer and extract it into dest_dir.

        Existing files are never overwritten: if a name is taken, the new file
        is saved as "name (1).ext" and so on. Returns the paths actually used.
        """
        code = _check_code(code)
        os.makedirs(dest_dir, exist_ok=True)
        if wait:
            self._wait_for_start(code)
        # Download to a temporary file beside the destination rather than into
        # memory, so transfers can be larger than the available RAM.
        tmp_path = _create_unique(os.path.join(dest_dir, f".beamit-{code}.part"))
        try:
            with open(tmp_path, "wb") as fh:
                ctype, cdisp = self._download_to(code, fh)
            saved = self._save_download(code, tmp_path, dest_dir, ctype, cdisp, raw)
        finally:
            if os.path.exists(tmp_path):
                os.remove(tmp_path)
        if on_progress is not None:
            on_progress(100.0)
        return saved

    def _save_download(
        self, code: str, tmp_path: str, dest_dir: str, ctype: str, cdisp: str, raw: bool
    ) -> list[str]:
        """Move or extract a finished download into dest_dir."""
        with open(tmp_path, "rb") as fh:
            head = fh.read(64)
        self._log(f"first 64 bytes: {head!r}")
        # A real .html file arrives as application/octet-stream; only the
        # website's own error page is served as something else.
        if (
            head[:15].lower() == b"<!doctype html>"
            and "octet-stream" not in ctype.lower()
        ):
            raise BeamItError(
                "GET /start returned the website HTML, not file data. The transfer "
                "is probably already stopped or expired. Start the receiver before "
                "the sender finishes uploading (receive waits by default)."
            )

        if not raw and "zip" in ctype.lower():
            return self._extract_zip(tmp_path, dest_dir)

        name = f"{code}.bin"
        if not raw:
            name = _filename_from_disposition(cdisp, name)
            if name in (".", ".."):
                name = f"{code}.bin"
        out_path = _create_unique(os.path.join(dest_dir, name))
        os.replace(tmp_path, out_path)
        self._log(f"saved {out_path}")
        return [out_path]

    def _extract_zip(self, zip_path: str, dest_dir: str) -> list[str]:
        saved: list[str] = []
        try:
            with zipfile.ZipFile(zip_path) as zf:
                for info in zf.infolist():
                    if info.is_dir():
                        continue
                    # Preserve folder structure, but guard against path
                    # traversal (absolute paths or ".." components).
                    rel = info.filename.replace("\\", "/").lstrip("/")
                    parts = [p for p in rel.split("/") if p not in ("", ".", "..")]
                    if not parts:
                        continue
                    out_path = os.path.join(dest_dir, *parts)
                    os.makedirs(os.path.dirname(out_path) or dest_dir, exist_ok=True)
                    out_path = _create_unique(out_path)
                    try:
                        with zf.open(info) as src, open(out_path, "wb") as dst:
                            shutil.copyfileobj(src, dst, COPY_SIZE)
                    except BaseException:
                        os.remove(out_path)  # don't leave a truncated file
                        raise
                    saved.append(out_path)
        except (zipfile.BadZipFile, zlib.error, EOFError) as exc:
            raise BeamItError(
                f"downloaded archive is corrupt or truncated: {exc}"
            ) from exc
        return saved
