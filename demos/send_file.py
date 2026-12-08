"""Demo: send a file and print the code for the recipient.

Usage: python demos/send_file.py path/to/file
"""

import sys

from beamit import BeamIt


if len(sys.argv) != 2:
    raise SystemExit("usage: python demos/send_file.py path/to/file")

b = BeamIt(verbose=True)
code = b.send([sys.argv[1]], on_code=lambda c: print("transfer ID:", c))
print("done:", code)
