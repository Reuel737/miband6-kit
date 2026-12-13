# Requer as classes Java do Gadgetbridge compiladas em /tmp (veja o README da pasta tests).
import os, subprocess, sys
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from miband6 import ecdh_b163 as E
for i in range(5):
    a = E.generate_private(); b = E.generate_private(); pb = E.generate_public(b)
    out = subprocess.run(["java","-cp","/tmp/jtest","T",a.hex(),pb.hex()],capture_output=True,text=True).stdout.split()
    assert out[0] == E.generate_public(a).hex(), "pub mismatch"
    assert out[1] == E.shared_secret(a, pb).hex(), "shared mismatch"
print("Java x Python: identicos")
