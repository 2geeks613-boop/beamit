"""beamit — a client for the JustBeamIt v0 transfer API.

Inspired by pybeamit by Carter Temm (MIT licensed), but targets the newer
api.justbeamit.com/v0 protocol and is not a drop-in replacement for it.

Public API:

    from beamit import BeamIt, BeamItError

    # Sender: blocks until the upload is done; on_code gets the ID right away.
    BeamIt().send(["file.zip"], on_code=print)

    # Receiver, in another process or on another machine:
    BeamIt().receive("abc123", "downloads")
"""

from .client import (
    BeamIt,
    BeamItError,
    FileEntry,
    ProgressCallback,
    ProgressDetailCallback,
    get_manifest,
)
from .cli import main
from .version import __version__

__all__ = [
    "BeamIt",
    "BeamItError",
    "FileEntry",
    "ProgressCallback",
    "ProgressDetailCallback",
    "get_manifest",
    "main",
    "__version__",
]
