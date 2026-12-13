"""ECDH sobre a curva binaria NIST B-163 (sect163r2), no formato usado pela Mi Band 6.

Porte em Python do ECDH_B163.java do Gadgetbridge (que por sua vez porta o tiny-ECDH-c).
Formato dos bytes:
  - chave privada: 24 bytes little-endian
  - chave publica / segredo compartilhado: x (24 bytes LE) || y (24 bytes LE) = 48 bytes

Licenca: AGPL-3.0 (derivado do Gadgetbridge).
"""
import os

CURVE_DEGREE = 163
PRV_KEY_SIZE = 24
PUB_KEY_SIZE = 48

# x^163 + x^7 + x^6 + x^3 + 1
POLY = (1 << 163) | 0xC9
COEFF_B = 0x20A601907B8C953CA1481EB10512F78744A3205FD
BASE_X = 0x3F0EBA16286A2D57EA0991168D4994637E8343E36
BASE_Y = 0x0D51FBC6C71A0094FA2CDD545B11C5C0C797324F1
BASE_ORDER = 0x40000000000000000000292FE77E70C12A4234C33


def _deg(x: int) -> int:
    """Numero do bit 1 mais alto + 1 (igual a bitvec_degree)."""
    return x.bit_length()


def _mul(x: int, y: int) -> int:
    """Multiplicacao em GF(2^163)."""
    z = 0
    while y:
        if y & 1:
            z ^= x
        y >>= 1
        x <<= 1
        if x >> CURVE_DEGREE & 1:
            x ^= POLY
    return z


def _inv(x: int) -> int:
    """Inverso em GF(2^163) (algoritmo de Euclides binario, como no tiny-ECDH)."""
    u, v, g, z = x, POLY, 0, 1
    while u != 1:
        i = _deg(u) - _deg(v)
        if i < 0:
            u, v = v, u
            g, z = z, g
            i = -i
        u ^= v << i
        z ^= g << i
    return z


def _double(x: int, y: int):
    if x == 0:
        return 0, 0
    l = _mul(_inv(x), y) ^ x
    ny = _mul(x, x)
    nx = _mul(l, l) ^ l ^ 1  # a = 1
    ny ^= _mul(l ^ 1, nx)
    return nx, ny


def _add(x1: int, y1: int, x2: int, y2: int):
    if x2 == 0 and y2 == 0:
        return x1, y1
    if x1 == 0 and y1 == 0:
        return x2, y2
    if x1 == x2:
        if y1 == y2:
            return _double(x1, y1)
        return 0, 0
    a = y1 ^ y2
    b = x1 ^ x2
    c = _mul(_inv(b), a)
    d = _mul(c, c) ^ c ^ b ^ 1  # a = 1
    y3 = y1 ^ _mul(x1 ^ d, c) ^ d
    return d, y3


def _point_mul(x: int, y: int, k: int):
    rx, ry = 0, 0
    for i in range(_deg(k) - 1, -1, -1):
        rx, ry = _double(rx, ry)
        if k >> i & 1:
            rx, ry = _add(rx, ry, x, y)
    return rx, ry


def _on_curve(x: int, y: int) -> bool:
    if x == 0 and y == 0:
        return False
    # y^2 + x*y == x^3 + x^2 + b
    return (_mul(y, y) ^ _mul(x, y)) == (_mul(_mul(x, x), x) ^ _mul(x, x) ^ COEFF_B)


def _clamp(priv: int) -> int:
    # limpa bits >= deg(ordem)-1, igual ao codigo original
    return priv & ((1 << (_deg(BASE_ORDER) - 1)) - 1)


def _to_bytes(v: int) -> bytes:
    return v.to_bytes(PRV_KEY_SIZE, "little")


def _from_bytes(b: bytes) -> int:
    return int.from_bytes(b, "little")


def generate_private() -> bytes:
    """Gera uma chave privada valida (grau suficiente, como o original exige)."""
    while True:
        k = os.urandom(PRV_KEY_SIZE)
        if _deg(_from_bytes(k)) >= CURVE_DEGREE // 2:
            return k


def generate_public(priv: bytes) -> bytes:
    k = _from_bytes(priv)
    if _deg(k) < CURVE_DEGREE // 2:
        raise ValueError("chave privada pequena demais")
    x, y = _point_mul(BASE_X, BASE_Y, _clamp(k))
    return _to_bytes(x) + _to_bytes(y)


def shared_secret(priv: bytes, remote_pub: bytes) -> bytes:
    if len(remote_pub) != PUB_KEY_SIZE:
        raise ValueError("chave publica remota deve ter 48 bytes")
    rx = _from_bytes(remote_pub[:24])
    ry = _from_bytes(remote_pub[24:])
    if not _on_curve(rx, ry):
        raise ValueError("chave publica remota fora da curva")
    x, y = _point_mul(rx, ry, _clamp(_from_bytes(priv)))
    return _to_bytes(x) + _to_bytes(y)
