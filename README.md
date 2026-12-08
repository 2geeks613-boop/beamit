# beamit

Hello. This is a small Python client and CLI for the JustBeamIt v0 API. It
uses nothing but the standard library, so there's nothing to install beyond
Python itself.

## Why I made this

Here's the situation I was in. I needed to get files off my home server and
onto the computers at my yeshiva. Those machines are filtered by Techloq and
most of the internet is blocked, but for whatever reason justbeamit.com is
allowed on nearly all of them. So rather than opening a browser and dragging
files around by hand, I wanted to drive the whole thing from a script.

Now I can kick off a transfer from a Tailscale console, an SMS bridge, a cron
job, whatever I can wire up, and the person on the other end just opens the
link. No browser on my side, no clicking, no "can you drag this into the box
for me".

## How it was built

I should be upfront about this. I recorded a few .har files from real
transfers (a tiny file, one over 10 MB, one over 100 MB, a multi-file one),
gave them to DeepSeek, and let it work out the protocol and write the code. I
tested it against real transfers and cleaned it up afterwards, but I didn't
reverse-engineer it by hand and I'm not going to pretend otherwise.

It was a short project, mostly for fun, to solve a problem I actually had.
Bugs and rough edges are likely. If you find any, or you want to improve
something, please open an issue or a PR. I'd be glad to hear from you.

## Contact

Open an issue or a PR here on GitHub, or email me at yst.mtools@gmail.com.
Email is usually faster.

## A note in Yiddish

איך האָב געשריבן דעם קאָד כּדי אַריבערצופֿירן טעקעס פֿון מײַן סערווער אין דער
היים צו די קאָמפּיוטערס אין דער ישיבֿה. פֿאַר עטלעכע סיבות איז די וועבזײַט
Justbeamit.com אָפֿן אויף כּמעט אַלע קאָמפּיוטערס וואָס זענען פֿילטרירט דורך
„טעכלאָק“ (Techloq); דעריבער דאַרף מען קענען אַריבערפֿירן טעקעס צו רובֿ
פֿילטרירטע קאָמפּיוטערס. איר קענט זיך פֿרײַ פֿאַרבינדן מיט מיר דורך
yst.mtools@gmail.com.

## Credit

Inspired by [pybeamit](https://github.com/cartertemm/pybeamit) by Carter Temm
(MIT). Not a drop-in replacement; pybeamit targets an older protocol.

## Getting it

```
pip install beamit
```

Or if you'd rather build from source:

```
git clone https://github.com/2geeks613-boop/beamit.git
cd beamit
pip install .
```

## Using the CLI

Send one or more files or folders. Folders are sent recursively and keep
their structure:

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

To receive, give it the code:

```
$ beamit receive abc123 -d downloads
downloads/file.zip
```

And if you just want to peek at a transfer before committing to it:

```
$ beamit info abc123
status: WAITING
files:  1
  file.zip (12345 bytes, application/zip)
```

Flags: `-v/--verbose`, `-q/--quiet`, `--raw` (save bytes verbatim),
`--no-wait` (skip manifest polling).

## Using it as a library

If you'd rather script it yourself:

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

The v0 API is undocumented, so this client was built by watching what the
browser does. Here are the bits that aren't obvious, in case you're curious or
you want to fix something:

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

Issues and PRs are very welcome. To run the tests:

```
pip install -e '.[test]'
pytest
```

## License

MIT, see `LICENSE`. This project is unofficial and not endorsed by
JustBeamIt.
