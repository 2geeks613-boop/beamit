"""Demo: receive a transfer by code into ./downloaded."""

import os
import sys

from beamit import BeamIt


code = sys.argv[1]
os.makedirs("downloaded", exist_ok=True)
b = BeamIt(verbose=True)
saved = b.receive(code, "downloaded")
for path in saved:
    print(path)
