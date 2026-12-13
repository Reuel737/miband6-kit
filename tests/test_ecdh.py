"""Valida o porte ECDH B-163 contra a biblioteca cryptography (curva SECT163R2)."""
import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from miband6 import ecdh_b163 as E
from cryptography.hazmat.primitives.asymmetric import ec

def w2i(words):
    return sum(w << (32 * i) for i, w in enumerate(words))

def test_constants():
    assert E.POLY == w2i([0xc9, 0, 0, 0, 0, 0x8])
    assert E.COEFF_B == w2i([0x4a3205fd, 0x512f7874, 0x1481eb10, 0xb8c953ca, 0x0a601907, 0x2])
    assert E.BASE_X == w2i([0xe8343e36, 0xd4994637, 0xa0991168, 0x86a2d57e, 0xf0eba162, 0x3])
    assert E.BASE_Y == w2i([0x797324f1, 0xb11c5c0c, 0xa2cdd545, 0x71a0094f, 0xd51fbc6c, 0x0])
    assert E.BASE_ORDER == w2i([0xa4234c33, 0x77e70c12, 0x000292fe, 0, 0, 0x4])
    assert E._on_curve(E.BASE_X, E.BASE_Y)

def test_against_cryptography():
    for _ in range(5):
        a = E.generate_private(); b = E.generate_private()
        pa, pb = E.generate_public(a), E.generate_public(b)
        s1, s2 = E.shared_secret(a, pb), E.shared_secret(b, pa)
        assert s1 == s2
        # mesma conta com a lib de referencia (escalar ja "clampado")
        ka = E._clamp(int.from_bytes(a, "little"))
        priv = ec.derive_private_key(ka, ec.SECT163R2())
        nums = priv.public_key().public_numbers()
        assert nums.x == int.from_bytes(pa[:24], "little")
        assert nums.y == int.from_bytes(pa[24:], "little")
        xb = int.from_bytes(pb[:24], "little"); yb = int.from_bytes(pb[24:], "little")
        peer = ec.EllipticCurvePublicNumbers(xb, yb, ec.SECT163R2()).public_key()
        ref = priv.exchange(ec.ECDH(), peer)
        assert int.from_bytes(ref, "big") == int.from_bytes(s1[:24], "little")

if __name__ == "__main__":
    test_constants(); test_against_cryptography(); print("ECDH OK")
