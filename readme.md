# beamit

A Python client and CLI for the **JustBeamIt v0** transfer API
(`api.justbeamit.com/v0`). Stdlib only — no dependencies.

Inspired by [pybeamit](https://github.com/cartertemm/pybeamit) by Carter Temm
(MIT), but targets the newer v0 protocol and is **not** a drop-in replacement.

## Install

```
pip install beamit
```

Or from source:

```
git clone https://github.com/YOURNAME/beamit.git
cd beamit
pip install .
```

## CLI

Send one or more files or folders (folders are sent recursively, preserving
their structure):

```
$ beamit send file.zip
code: abc123
waiting for receiver...
done: abc123

$ beamit send my-folder/
code: abc123
waiting for receiver...
done: abc123
```
````

beamit/readme.md
````
<<<<<<< SEARCH
- **Single vs multi-file**: one file is streamed as raw bytes
  (`Content-Type: application/octet-stream`); multiple files are zipped
  (`Content-Type: application/zip`). Trust the Content-Type, not the magic
  bytes — `.xlsx`/`.docx` are ZIPs too.

Receive by code:

```
$ beamit receive abc123 -d downloads
downloads/file.zip
```

Inspect a transfer:

```
$ beamit info abc123
status: WAITING
files:  1
  file.zip (12345 bytes, application/zip)
```

Flags: `-v/--verbose`, `-q/--quiet`, `--raw` (save bytes verbatim),
`--no-wait` (skip manifest polling).

## Library

```python
from beamit import BeamIt

b = BeamIt()

# Sender
code = b.send(["file.zip"], on_code=print, on_progress=lambda p: print(f"{p:.0f}%"))

# Receiver
saved = b.receive(code, "downloads", on_progress=lambda p: print(f"{p:.0f}%"))
print(saved)
```

## Protocol notes

The v0 API is undocumented; this client was built by observing the browser.
The non-obvious bits:

- **Cloudflare blocks the default urllib User-Agent** (error 1010). We send a
  browser UA.
- **`/wait` is a WebSocket**, not a poll. It pushes `SYNC_TRANSFER` then
  `START_TRANSFER`. We implement a minimal RFC 6455 client inline.
- **Sender flow**: `POST /transfer` → wait for `SYNC_TRANSFER` →
  `PATCH /sync` (manifest) → wait for `START_TRANSFER` → `PATCH /transfer`
  (bytes) → `PATCH /stop`.
- **Receiver flow**: poll `GET /transfer/{code}` until the manifest lists
  files, then `GET /transfer/{code}/start`. A 500 "stream initialized" from
  the poll means the sender is already uploading — proceed to `/start`.
- **Single vs multi-file**: one file is streamed as raw bytes
  (`Content-Type: application/octet-stream`); multiple files are zipped
  (`Content-Type: application/zip`). Trust the Content-Type, not the magic
  bytes — `.xlsx`/`.docx` are ZIPs too.
- **Filenames** in `Content-Disposition` are raw UTF-8 decoded as Latin-1;
  re-encode to recover the original name.
- **Race**: if the sender calls `/stop` before the receiver calls `/start`,
  `/start` returns the website HTML. `receive()` polls first by default.

## Contributing

Issues and PRs welcome. Run the tests with:

```
pip install -e '.[test]'
pytest
```

## License

MIT. See `license`.
