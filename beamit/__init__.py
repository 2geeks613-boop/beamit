"""beamit — a client for the JustBeamIt v0 transfer API.

Inspired by pybeamit by Carter Temm (MIT licensed), but targets the newer
api.justbeamit.com/v0 protocol and is not a drop-in replacement for it.

Public API:

    from beamit import BeamIt, BeamItError

    b = BeamIt()
    code = b.send(["file.zip"], on_code=print)
    b.receive(code, "downloads")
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
