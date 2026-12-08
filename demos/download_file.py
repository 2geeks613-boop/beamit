"""Demo: receive a transfer by code into ./downloaded.

Usage: python demos/download_file.py CODE
"""

import os
import sys

from beamit import BeamIt


if len(sys.argv) != 2:
    raise SystemExit("usage: python demos/download_file.py CODE")

code = sys.argv[1]
os.makedirs("downloaded", exist_ok=True)
b = BeamIt(verbose=True)
saved = b.receive(code, "downloaded")
for path in saved:
    print(path)
