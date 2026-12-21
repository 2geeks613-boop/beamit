"""Command-line interface for beamit."""

from __future__ import annotations

import argparse
import sys
import time

from .client import BeamIt, BeamItError, get_manifest
from .constants import ORIGIN
from .version import __version__


def _format_bytes(n: int) -> str:
    # Decimal (SI) units, matching what the JustBeamIt browser UI shows.
    units = ("B", "kB", "MB", "GB", "TB", "PB")
    value = float(n)
    for unit in units:
        if value < 1000.0 or unit == units[-1]:
            if unit == "B":
                return f"{int(value)} {unit}"
            return f"{value:.1f} {unit}"
        value /= 1000.0
    return f"{int(n)} B"


def _format_eta(eta: float | None) -> str:
    if eta is None:
        return "--:--"
    secs = int(round(eta))
    if secs < 0:
        secs = 0
    mins, secs = divmod(secs, 60)
    hours, mins = divmod(mins, 60)
    if hours:
        return f"{hours:d}:{mins:02d}:{secs:02d}"
    return f"{mins:02d}:{secs:02d}"


def _progress(pct: float) -> None:
    print(f"\r{pct:5.1f}%", end="", file=sys.stderr, flush=True)


def _progress_detail(pct: float, sent: int, total: int, eta: float | None) -> None:
    print(
        f"\r{pct:5.1f}%  {_format_bytes(sent)} / {_format_bytes(total)}  "
        f"eta {_format_eta(eta)}",
        end="",
        file=sys.stderr,
        flush=True,
    )


def _cmd_send(args: argparse.Namespace) -> int:
    b = BeamIt(verbose=args.verbose)
    quiet = args.quiet or args.script

    def announce(code: str) -> None:
        if args.script:
            # Machine-readable: emit the code immediately so callers can
            # capture it while the upload continues.
            print(code, flush=True)
            return
        # The code to type into justbeamit.com, then a link that opens it.
        print(code, flush=True)
        print(f"{ORIGIN}/{code}", flush=True)
        print("waiting for receiver...", flush=True)

    summary: dict[str, int] = {"input": 0, "uploaded": 0}

    def record_summary(input_bytes: int, uploaded_bytes: int) -> None:
        summary["input"] = input_bytes
        summary["uploaded"] = uploaded_bytes

    started = time.monotonic()
    code = b.send(
        args.files,
        on_code=announce,
        on_progress_detail=_progress_detail if not quiet else None,
        on_summary=record_summary,
    )
    elapsed = time.monotonic() - started
    if not quiet:
        # Clear the in-place progress line before printing the summary.
        print("\r\033[K", end="", file=sys.stderr, flush=True)
    if not args.script:
        parts: list[str] = []
        if summary["uploaded"] < summary["input"]:
            parts.append(
                f"compressed {_format_bytes(summary['input'])} to "
                f"{_format_bytes(summary['uploaded'])}"
            )
        elif summary["uploaded"] > summary["input"]:
            parts.append(
                f"zipped {_format_bytes(summary['input'])} to "
                f"{_format_bytes(summary['uploaded'])}"
            )
        parts.append(
            f"sent {_format_bytes(summary['uploaded'])} in {elapsed:.1f}s"
        )
        print(", ".join(parts))
        print(f"done: {code}")
    return 0


def _cmd_receive(args: argparse.Namespace) -> int:
    b = BeamIt(verbose=args.verbose)
    quiet = args.quiet or args.script
    saved = b.receive(
        args.code,
        args.dest,
        raw=args.raw,
        wait=args.wait,
        on_progress=_progress if not quiet else None,
    )
    if not quiet:
        print()
    for path in saved:
        print(path)
    return 0


def _cmd_info(args: argparse.Namespace) -> int:
    manifest = get_manifest(args.code)
    status = manifest.get("status")
    files = manifest.get("files") or []
    print(f"status: {status}")
    print(f"files:  {len(files)}")
    for f in files:
        size = f.get("size") or 0
        print(f"  {f.get('name')} ({_format_bytes(size)}, {f.get('type')})")
    return 0


def _add_output_flags(parser: argparse.ArgumentParser, *, default) -> None:
    """Add the flags accepted both before and after the subcommand.

    Subcommands pass default=SUPPRESS so that leaving a flag out there doesn't
    reset one given before the subcommand.
    """
    parser.add_argument(
        "-v", "--verbose", action="store_true", default=default, help="verbose logging"
    )
    parser.add_argument(
        "-q", "--quiet", action="store_true", default=default, help="suppress progress"
    )
    parser.add_argument(
        "--script",
        action="store_true",
        default=default,
        help=(
            "scripting-friendly output: no progress or chatter, and emit only "
            "machine-readable values on stdout (the transfer ID for 'send', "
            "the saved paths for 'receive')"
        ),
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="beamit",
        description="Send and receive files via JustBeamIt (v0 API).",
    )
    parser.add_argument("--version", action="version", version=f"beamit {__version__}")
    _add_output_flags(parser, default=False)
    sub = parser.add_subparsers(dest="command", required=True)

    p_send = sub.add_parser("send", help="send one or more files")
    _add_output_flags(p_send, default=argparse.SUPPRESS)
    p_send.add_argument("files", nargs="+", help="local file paths")
    p_send.set_defaults(func=_cmd_send)

    p_recv = sub.add_parser("receive", help="receive a transfer by ID")
    _add_output_flags(p_recv, default=argparse.SUPPRESS)
    p_recv.add_argument("code", help="6-character transfer ID")
    p_recv.add_argument("-d", "--dest", default=".", help="destination directory")
    p_recv.add_argument(
        "--raw",
        action="store_true",
        help="save the downloaded bytes verbatim (no unzip) for inspection",
    )
    p_recv.add_argument(
        "--no-wait",
        dest="wait",
        action="store_false",
        help="do not poll the manifest; call /start immediately",
    )
    p_recv.set_defaults(wait=True)
    p_recv.set_defaults(func=_cmd_receive)

    p_info = sub.add_parser("info", help="show a transfer's manifest")
    _add_output_flags(p_info, default=argparse.SUPPRESS)
    p_info.add_argument("code", help="6-character transfer ID")
    p_info.set_defaults(func=_cmd_info)

    args = parser.parse_args(argv)
    try:
        return args.func(args)
    except BeamItError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    except OSError as exc:
        print(f"error: {exc.strerror or exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("interrupted", file=sys.stderr)
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
