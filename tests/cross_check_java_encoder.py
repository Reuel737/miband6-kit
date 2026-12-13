# Requer as classes Java do Gadgetbridge compiladas em /tmp (veja o README da pasta tests).
import os, subprocess, sys
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from miband6 import protocol as P
cases = 0
for mtu in (23, 100, 247):
    for n in (5, 30, 120, 400):
        for encrypt in (False, True):
            key = os.urandom(16); seq = int.from_bytes(os.urandom(3), "little"); data = os.urandom(n)
            out = subprocess.run(["java","-cp","/tmp/jenc/out","E",str(mtu),key.hex(),str(seq),str(0x90),data.hex(),str(encrypt).lower()],
                                 capture_output=True,text=True).stdout.split()
            enc = P.Chunked2021Encoder(extended=True, mtu=mtu, session_key=key, seq=seq)
            py = [c.hex() for c in enc.encode(0x90, data, encrypt)] + [c.hex() for c in enc.encode(0x90, data, encrypt)]
            assert py == out, (mtu, n, encrypt)
            cases += 1
print(f"Encoder Python == Java do Gadgetbridge em {cases} casos (2 mensagens seguidas cada)")
