"""Demo: send a file and print the code for the recipient."""

from beamit import BeamIt


b = BeamIt(verbose=True)
code = b.send(["resources/file.wav"], on_code=lambda c: print("code:", c))
print("done:", code)
