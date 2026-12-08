# beamit

Hi. This is a small Python client and CLI for the **JustBeamIt v0** transfer
API (`api.justbeamit.com/v0`). It's stdlib only — no dependencies, nothing to
install beyond Python itself.

## Why this exists

I wrote this for a very specific, slightly awkward problem: I needed to get
files off my home server and onto the computers at my yeshiva. Those machines
are locked down hard — most of the internet is blocked — but for whatever
reason `justbeamit.com` is on the allow-list of almost every Techloq-filtered
machine. So the obvious move was: use JustBeamIt, but drive it from a script
instead of a browser.

That means I can kick off a transfer from a Tailscale console, an SMS bridge,
a cron job, or any other automation I can wire up, and the person on the other
end just opens a link. No browser on my side, no clicking, no "can you drag
this into the box for me".

## How it was built (be honest)

This was very much a vibe-coded project. I captured a handful of `.har` files
from real transfers — a tiny file, something over 10 MB, something over
100 MB, a multi-file transfer — handed them to DeepSeek, and let it work out
the protocol and write the code. I reviewed it, tested it against real
transfers, and cleaned it up, but I'm not going to pretend I sat down and
reverse-engineered every byte by hand.

It was a short project, done for fun, to solve a problem I actually had. If
you find bugs, rough edges, or things that could be done better, I'd genuinely
love to hear about it.

## Contact

- Open an issue or a pull request here on GitHub.
- Or email me directly: **yst.mtools@gmail.com** — that's usually faster.

## A note in Yiddish

איך האָב געשריבן דעם קאָד כּדי אַריבערצופֿירן טעקעס פֿון מײַן סערווער אין דער
היים צו די קאָמפּיוטערס אין דער ישיבֿה. פֿאַר עטלעכע סיבות איז די וועבזײַט
Justbeamit.com אָפֿן אויף כּמעט אַלע קאָמפּיוטערס וואָס זענען פֿילטרירט דורך
„טעכלאָק“ (Techloq); דעריבער דאַרף מען קענען אַריבערפֿירן טעקעס צו רובֿ
פֿילטרירטע קאָמפּיוטערס. איר קענט זיך פֿרײַ פֿאַרבינדן מיט מיר דורך
yst.mtools@gmail.com.

## Credit where it's due

Inspired by [pybeamit](https://github.com/cartertemm/pybeamit) by Carter Temm
(MIT). This is **not** a drop-in replacement for it — pybeamit targets an older
protocol, this one targets v0.

## Install

```
pip install beamit
```

Or from source:

```
git clone https://github.com/2geeks613-boop/beamit.git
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
sent 12.3 MB in 4.5s
done: abc123

$ beamit send my-folder/
code: abc123
waiting for receiver...
compressed 209.7 MB to 204.2 kB, sent 204.2 kB in 3.1s
done: abc123
```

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

Issues and PRs are very welcome — this is a hobby project and I'm happy to
learn from people who know more than I do. Run the tests with:

```
pip install -e '.[test]'
pytest
```

## License

MIT. See `LICENSE`. Short version: use it, fork it, ship it, just don't blame
me if it breaks. It's unofficial and not endorsed by JustBeamIt.
