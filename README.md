# beamit

This is a small Python client and CLI for the JustBeamIt v0 API. It
uses nothing but the standard library, so there's nothing to install beyond
Python itself.

## Why I made this

Here's the situation I was in. I needed to get files off my home server and
onto heavily blocked public computers, and vice versa. Those machines are
filtered by Techloq and most of the internet is blocked, but for whatever
reason Techloq allows justbeamit.com on nearly all of its plans. So I wanted a
way to script file transfers to justbeamit.com.

Now I can kick off a transfer from a Tailscale console, an SMS bridge, a cron
job, whatever I can wire up, and then open the link in the browser of the
public computer. The code is short enough to type by hand if I'm copying it
off an SMS.

## Sending files to non-geeks

One of the nicest things about this setup is that the *recipient* doesn't
need to install anything, run any commands, or even know what a terminal is.
You run `beamit send` on your machine, get a 6-character transfer ID, and
send that transfer ID to the recipient however you like — SMS, WhatsApp,
email, a note on a post-it. They open
[justbeamit.com](https://justbeamit.com), type the transfer ID into the box,
and click download. That's it.

The JustBeamIt website is deliberately simple: one text box, one button, no
account, no sign-up, no app. That makes it a good fit for sending files to
parents, clients, colleagues, or anyone else who'd rather not deal with
Dropbox links, expiring WeTransfer emails, or "just install this app". The
transfer ID is short enough to read out over the phone.

So the workflow is:

1. You: `beamit send holiday-photos.zip` → prints `abc123` and,
   below it, the link `https://justbeamit.com/abc123`.
2. You: text the transfer ID (or the link) to your mum.
3. Her: opens justbeamit.com, types `abc123`, clicks download. Or she just
   opens the link.

No account on either side, and nothing to install for the person receiving.

## How it was built (in all honesty)

I recorded a few .har files from real transfers (a tiny file, one over 10 MB,
one over 100 MB, a multi-file one, a folder, etc.), gave them to DeepSeek, and
let it work out the protocol and write the code. I tested it against real
transfers and got it to fix any bug I could find through many more transfers
and by using it in daily life, but I didn't reverse-engineer it by hand and
I'm not going to pretend otherwise. If you want to know what those .har files
actually revealed, the "What the .har files actually told us" section below is
the write-up.

It was a short project, mostly for fun, to solve a problem I actually had.
Bugs and rough edges are likely. If you find any, or you want to improve
something or add a new feature, please open an issue or a PR. I'd be glad to
hear from you.

## Contact

Open an issue or a PR here on GitHub, or email me at yst.mtools@gmail.com.
Email is usually faster.

## Yiddish Version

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

If you just want the `beamit` command, use [pipx](https://pipx.pypa.io):

```
pipx install beamit
```

If you want to use it from your own Python code, use pip:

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
abc123
https://justbeamit.com/abc123
waiting for receiver...
sent 12.3 MB in 4.5s
done: abc123

$ beamit send my-folder/
abc123
https://justbeamit.com/abc123
waiting for receiver...
compressed 209.7 MB to 204.2 MB, sent 204.2 MB in 3.1s
done: abc123
```

To receive, give it the transfer ID:

```
$ beamit receive abc123 -d downloads
downloads/file.zip
```

Existing files are never overwritten. If `file.zip` is already there, the new
one is saved as `file (1).zip`.

And if you just want to peek at a transfer before committing to it:

```
$ beamit info abc123
status: WAITING
files:  1
  file.zip (12.3 kB, application/zip)
```

Flags for every command: `-v/--verbose`, `-q/--quiet`, and `--script` (print
only the transfer ID or the saved paths, for use in scripts).

Flags for `receive`: `-d/--dest` (where to save), `--raw` (save bytes
verbatim), `--no-wait` (skip manifest polling).

## Using it as a library

If you'd rather script it yourself:

```python
# Sender
from beamit import BeamIt

BeamIt().send(["file.zip"], on_code=print, on_progress=lambda p: print(f"{p:.0f}%"))
```

`send()` doesn't return until the receiver has connected and the upload is
finished, so use `on_code` to get the transfer ID while it waits. Then, on the
other machine:

```python
# Receiver
from beamit import BeamIt

saved = BeamIt().receive("abc123", "downloads")
print(saved)
```

## Protocol notes

The v0 API is undocumented, so this client was built by watching what the
browser does. There's a machine-readable description of every endpoint in
[`openapi.yaml`](openapi.yaml) — load it into Swagger Editor, Postman, or
`openapi-generator` if you want to poke at the API yourself or port this to
another language.

Here are the bits that aren't obvious, in case you're curious or you want to
fix something:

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

### What the .har files actually told us

`openapi.yaml` gives you the shape of each endpoint. This section is the
narrative version — the things you'd only notice by reading through real
captured traffic, which is how this client was built. If you're writing your
own client, read this before you start.

**There is no authentication.** No API key, no token, no cookie. The only
identifier is the 6-character transfer ID returned by `POST /transfer`, and
anyone who has it can receive the transfer. That's the whole security model.

**The sender and receiver are in lockstep.** The sender can't just upload
whenever it likes — it has to wait for the receiver to show up. The sequence
is:

1. Sender: `POST /transfer` → gets a transfer ID.
2. Sender: opens the `/wait` WebSocket and blocks.
3. Receiver: opens the link, which polls `GET /transfer/{code}`.
4. Server pushes `SYNC_TRANSFER` down the WebSocket.
5. Sender: `PATCH /sync` with the manifest (JSON, as `text/plain`).
6. Receiver: sees files in the manifest, calls `GET /start`.
7. Server pushes `START_TRANSFER` down the WebSocket.
8. Sender: `PATCH /transfer` with the bytes, in 10 MiB chunks.
9. Sender: `PATCH /stop` when done.

If you get the order wrong, things fail in confusing ways. In particular, if
the sender calls `/stop` before the receiver calls `/start`, the receiver gets
the JustBeamIt homepage HTML back instead of file data — no error, just HTML.
That's why `receive()` polls the manifest first by default.

**`/wait` is a WebSocket, not a poll.** It's a plain RFC 6455 connection that
pushes JSON text frames of the form `{"data": "SYNC_TRANSFER"}`. No
authentication, no subprotocol, no ping/pong requirement (though we answer
pings anyway). The client in `beamit/websocket.py` is about 130 lines and
does nothing else.

**Chunks are exactly 10 MiB.** Not "about", not "up to" — the browser sends
`PATCH /transfer` bodies of exactly 10,485,760 bytes, with the final chunk
being whatever's left. Cloudflare rejects larger bodies. We match this
exactly, and we also send `Connection: close` on every chunk, because
otherwise long uploads die around the 200 MiB mark — presumably a per-
connection byte cap somewhere in Cloudflare or the origin.

**Single file vs multiple files changes the wire format.** One file is
uploaded as raw bytes and comes back as `application/octet-stream` with a
`Content-Disposition` filename. Two or more files are zipped on the fly and
come back as `application/zip`. The receiver has to branch on the
`Content-Type` header, *not* on magic bytes — `.docx`, `.xlsx`, `.epub` and
friends are ZIPs too, so sniffing the first four bytes will mislead you.

**The ZIP is built with per-file compression choices.** The browser uses
`STORE` for things that are already compressed (`.jpg`, `.mp4`, `.zip`,
`.docx`, etc.) and `DEFLATE` for everything else. We do the same — it saves
CPU for no loss, since deflating a JPEG just makes it slightly bigger.

**Filenames are UTF-8 sent as Latin-1.** The `Content-Disposition` header
contains the filename as raw UTF-8 bytes, but HTTP headers are nominally
Latin-1, so Python's `urllib` hands you mojibake. Re-encode as Latin-1 and
decode as UTF-8 to get the original name back. This matters for any non-ASCII
filename.

**Cloudflare is fussy about headers.** The default `Python-urllib/3.x`
User-Agent gets a 403 with error 1010 ("browser signature banned"). You need
a realistic browser UA, plus `Origin: https://justbeamit.com` and a matching
`Referer`. The receiver's `/start` request also wants a full browser-style
`Accept` header and `Upgrade-Insecure-Requests: 1`. We send all of these.

**The manifest is JSON but sent as `text/plain`.** `PATCH /sync` has a
`Content-Type: text/plain;charset=UTF-8` header but the body is
`{"files": [...]}`. Don't be clever and send `application/json` — the server
rejects it.

**Folder uploads preserve structure.** When you drop a folder onto the site,
each file's manifest `path` is `/<foldername>/<relative path>`, and the ZIP
entries use the same names. We replicate that in `_expand_paths()`.

**Errors are inconsistent.** Some failures come back as HTTP 500 with a JSON
body containing `{"data": {"error": "..."}}`; some come back as HTTP 200 with
`{"data": "ok"}` even when nothing happened; and the "stream initialized"
case is a 500 that actually means "you're too late, the sender is already
uploading, go straight to `/start`". The client handles each of these
explicitly rather than treating any non-200 as fatal.

## Contributing

Issues and PRs are very welcome. To run the tests:

```
pip install -e '.[test]'
pytest
```

## License

MIT, see `LICENSE`. This project is unofficial and not endorsed by
JustBeamIt.

