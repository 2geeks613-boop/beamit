# beamit

Hello. This is a small Python client and CLI for the JustBeamIt v0 API. It
uses nothing but the standard library, so there's nothing to install beyond
Python itself.

## Why I made this

Here's the situation I was in. I needed to get files off my home server and
onto heavily blocked public comuters and vive versa. Those machines are filtered by Techloq and
most of the internet is blocked, but for whatever reason Techloq allows justbeamit.com
on nearly all of its plans. So I wanted a way to script file ransfers to justbeamit.com.

Now I can kick off a transfer from a Tailscale console, an SMS bridge, a cron
job, whatever I can wire up, and open the link (an easy one to type up if i 
copying it off an SMS to) in the browser of the public computers easily. 

## How it was built (In all honesty)

I recorded a few .har files from real transfers (a tiny file, one over 10 MB, one over 100 MB, 
a multi-file one, a folder etc.), gave them to DeepSeek, and let it work out the protocol and 
write the code. I tested it against real transfers and got it to fix any bug
I could find through many more transfers and by using it in daily life, but I
didn't reverse-engineer it by hand and I'm not going to pretend otherwise. If
you want to do the same, the "Replicating this yourself" section below walks
through the process.

It was a short project, mostly for fun, to solve a problem I actually had.
Bugs and rough edges are likely. If you find any, or you want to improve/add a new feature,
something, please open an issue or a PR. I'd be glad to hear from you.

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

### Replicating this yourself

If you want to build your own client (or just understand how this one was
made), the process was:

1. Open justbeamit.com in a browser with DevTools open, on the Network tab,
   with "Preserve log" ticked.
2. Do a real transfer — send a small file, then a large one, then several
   files, then a folder. Save each session as a `.har` file (right-click the
   request list → "Save all as HAR with content").
3. Read through the requests in order. The interesting ones are `POST
   /transfer`, the WebSocket to `/wait`, `PATCH /sync`, `PATCH /transfer`, and
   `PATCH /stop` on the sender side, and `GET /transfer/{code}` plus `GET
   /transfer/{code}/start` on the receiver side.
4. Note the headers — `Origin`, `Referer`, `User-Agent`, and the exact
   `Content-Type` on each request. Cloudflare is fussy about these.
5. Replay them with `curl` first to confirm you understand the flow, then
   write the client.

The `.har` files themselves aren't in this repo (they contain real filenames
and payloads), but any transfer you make will produce equivalent ones.

## Contributing

Issues and PRs are very welcome. To run the tests:

```
pip install -e '.[test]'
pytest
```

## License

MIT, see `LICENSE`. This project is unofficial and not endorsed by
JustBeamIt.

