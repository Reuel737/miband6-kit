"""Testa o cliente contra uma 'pulseira' simulada que implementa o lado dela do protocolo.

A simulacao segue o que o Gadgetbridge espera da pulseira: auth classica (AES do aleatorio),
auth 2021 (ECDH B-163 + aleatorio cifrado duas vezes) e o canal chunked cifrado.
"""
import asyncio
import datetime as dt
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from miband6 import client as C  # noqa: E402
from miband6 import ecdh_b163 as E  # noqa: E402
from miband6 import protocol as P  # noqa: E402

KEY = bytes.fromhex("00112233445566778899aabbccddeeff")


class FakeChar:
    def __init__(self, uuid):
        self.uuid = uuid


class FakeService:
    def __init__(self, uuid, chars):
        self.uuid = uuid
        self.chars = {c: FakeChar(c) for c in chars}

    def get_characteristic(self, u):
        return self.chars.get(u)


class FakeServices:
    def __init__(self, with_2021):
        chars = [P.CHAR_AUTH, P.CHAR_DEVICE_EVENT, P.CHAR_CHUNKED, P.CHAR_BATTERY, P.CHAR_HR_MEASUREMENT,
                 P.CHAR_HR_CONTROL, P.CHAR_FIRMWARE_REV, P.CHAR_RAW_SENSOR_CONTROL, P.CHAR_RAW_SENSOR_DATA,
                 P.CHAR_CURRENT_TIME]
        if with_2021:
            chars += [P.CHAR_CHUNKED_2021_WRITE, P.CHAR_CHUNKED_2021_READ]
        self.all = FakeService("all", chars)
        self.alert = FakeService(P.SVC_IMMEDIATE_ALERT, [P.CHAR_ALERT_LEVEL])

    def get_characteristic(self, u):
        return self.all.get_characteristic(u)

    def get_service(self, u):
        return self.alert if u == P.SVC_IMMEDIATE_ALERT else None


class FakeBand:
    """Lado da pulseira."""

    def __init__(self, with_2021=True, wrong_key=False):
        self.services = FakeServices(with_2021)
        self.key = bytes(16) if wrong_key else KEY
        self.handlers = {}
        self.writes = []
        self.is_connected = False
        self.address = "AA:BB:CC:DD:EE:FF"
        self.priv = E.generate_private()
        self.rand = os.urandom(16)
        self.session = None
        self.decoder = P.Chunked2021Decoder(extended=True, on_payload=self._payload)
        self.encoder = P.Chunked2021Encoder(extended=True)
        self.received_2021 = []
        self.clock = bytes.fromhex("ea07050f01142f050000f4")  # 15/05/2026 01:20:47 -03:00, como na pulseira real

    # API do BleakClient usada pelo cliente
    async def connect(self):
        self.is_connected = True

    async def disconnect(self):
        self.is_connected = False

    async def start_notify(self, uuid, handler):
        self.handlers[uuid] = handler

    async def stop_notify(self, uuid):
        self.handlers.pop(uuid, None)

    async def read_gatt_char(self, uuid):
        if uuid == P.CHAR_BATTERY:
            return bytearray([0x0F, 77, 0])
        if uuid == P.CHAR_FIRMWARE_REV:
            return bytearray(b"1.0.6.20")
        if uuid == P.CHAR_CURRENT_TIME:
            return bytearray(self.clock)
        return bytearray()

    def _notify(self, uuid, data):
        asyncio.get_running_loop().call_soon(self.handlers[uuid], None, bytearray(data))

    async def write_gatt_char(self, char, data, response=None):
        uuid = char if isinstance(char, str) else char.uuid
        data = bytes(data)
        self.writes.append((uuid, data))
        if uuid == P.CHAR_AUTH:
            if data[:2] == bytes([0x02, 0x08]):
                self._notify(P.CHAR_AUTH, bytes([0x10, 0x02, 0x01]) + self.rand)
            elif data[0] == 0x03:
                ok = data[2:18] == P.aes_ecb_encrypt(self.rand, self.key)
                self._notify(P.CHAR_AUTH, bytes([0x10, 0x03, 0x01 if ok else 0x04]))
        elif uuid == P.CHAR_CHUNKED_2021_WRITE:
            self.decoder.decode(data)
        elif uuid == P.CHAR_CURRENT_TIME:
            assert response is True, "a pulseira so aceita Current Time com resposta"
            self.clock = data

    def _payload(self, type_, payload):
        if type_ == P.ENDPOINT_AUTH and payload[:4] == bytes([0x04, 0x02, 0x00, 0x02]):
            remote_pub = payload[4:52]
            shared = E.shared_secret(self.priv, remote_pub)
            self.session = bytes(shared[8 + i] ^ self.key[i] for i in range(16))
            self.decoder.session_key = self.session
            resp = bytes([0x10, 0x04, 0x01]) + self.rand + E.generate_public(self.priv)
            for ch in self.encoder.encode(P.ENDPOINT_AUTH, resp, encrypt=False):
                self._notify(P.CHAR_CHUNKED_2021_READ, ch)
        elif type_ == P.ENDPOINT_AUTH and payload[0] == 0x05:
            ok = (payload[1:17] == P.aes_ecb_encrypt(self.rand, self.key) and
                  payload[17:33] == P.aes_ecb_encrypt(self.rand, self.session))
            for ch in self.encoder.encode(P.ENDPOINT_AUTH, bytes([0x10, 0x05, 0x01 if ok else 0x25]), False):
                self._notify(P.CHAR_CHUNKED_2021_READ, ch)
        else:
            self.received_2021.append((type_, payload))


async def run(with_2021, mode="auto", wrong_key=False):
    fake = FakeBand(with_2021, wrong_key)
    C.BleakClient = lambda dev, timeout=20.0: fake  # injeta a pulseira falsa
    events = []
    band = C.MiBand6("x", KEY, auth_mode=mode, on_event=events.append)
    await band.connect()
    return band, fake, events


async def main():
    # 1) auth 2021
    band, fake, events = await run(True)
    assert band.protocol_2021, "deveria autenticar no protocolo 2021"
    # notificacao (vai pelo chunked antigo, type 0)
    await band.notify("Titulo", "Corpo da mensagem que e longa o bastante para varios pedacos")
    old = b"".join(d[3:] for u, d in fake.writes if u == P.CHAR_CHUNKED)
    assert old == P.encode_notification("Titulo", "Corpo da mensagem que e longa o bastante para varios pedacos")
    # estado de musica: vai pelo 2021 cifrado e a pulseira decifra igual
    await band.set_music(True, track="Slot 1")
    await asyncio.sleep(0)
    t, payload = fake.received_2021[-1]
    assert t == P.ENDPOINT_COMPAT and payload[:4] == bytes([0, 0, 0xC3, 0])
    body = payload[4:]
    assert body == P.encode_music_state(True, "Slot 1"), body.hex()
    # CRC/seq dentro do bloco cifrado batem
    # evento de musica vindo da pulseira
    fake._notify(P.CHAR_DEVICE_EVENT, bytes([0xFE, 0x03]))
    await asyncio.sleep(0.01)
    assert events[-1]["music"] == "next"
    # vibracao e bateria
    await band.vibrate(2, 400, 300)
    await asyncio.sleep(0)
    t, payload = fake.received_2021[-1]
    assert t == P.ENDPOINT_COMPAT and payload[:4] == bytes([0, 0, 0xC2, 0]), payload.hex()
    assert payload[4:] == bytes.fromhex("2000c2" "9001" "2c01" "9001" "0000"), payload[4:].hex()
    assert (await band.battery())["level"] == 77
    # relogio: acertado sozinho ao conectar
    got = await band.get_time()
    assert abs((got - dt.datetime.now().astimezone()).total_seconds()) < 5, got
    print("2021: auth, notificacao, musica cifrada, evento, vibracao, bateria, relogio OK")

    # sync_time=False nao mexe no relogio
    fake2 = FakeBand(True)
    C.BleakClient = lambda dev, timeout=20.0: fake2
    await C.MiBand6("x", KEY, sync_time=False).connect()
    assert fake2.clock == bytes.fromhex("ea07050f01142f050000f4")
    assert not any(u == P.CHAR_CURRENT_TIME for u, _ in fake2.writes)

    # codificacao de hora: bytes exatos que a Mi Band 6 real aceitou
    brt = dt.timezone(dt.timedelta(hours=-3))
    assert P.encode_current_time(dt.datetime(2026, 12, 12, 19, 28, 25, tzinfo=brt)).hex() == "ea070c0c131c19060000f4"
    assert P.parse_current_time(bytes.fromhex("ea070c0c131c1a060000f4")) == \
        dt.datetime(2026, 12, 12, 19, 28, 26, tzinfo=brt)

    # pacotes brutos capturados da Mi Band 6 real (variante zepp)
    r = P.parse_raw_sensor(bytes.fromhex("0700003517550000000000"))
    assert r == {"type": "timestamp", "index": 0, "sensor": "accel", "ms": 0x551735}, r
    r = P.parse_raw_sensor(bytes.fromhex("0700014f18550000000000"))
    assert r["sensor"] == "ppg"
    r = P.parse_raw_sensor(bytes.fromhex("0100cb4ecc4ed34ed54ed04ed44ed44ed74ed44ed44ed74ed64ed74e"))
    assert r["type"] == "ppg" and r["samples"][0] == 0x4ECB and len(r["samples"]) == 13
    r = P.parse_raw_sensor(bytes.fromhex("0000f6f94c0bf809"))
    assert r == {"type": "accel", "index": 0, "samples": [(-1546, 2892, 2552)]}, r
    print("relogio e pacotes brutos: OK")

    # stream bruto: a pulseira desliga sozinha (~72 s) com 10 02 07; keep_alive religa
    got_raw = []
    await band.probe_raw_sensor(got_raw.append, keep_alive=True)
    starts = lambda: sum(1 for u, d in fake.writes if u == P.CHAR_RAW_SENSOR_CONTROL and d == bytes([2]))
    assert starts() == 1
    fake._notify(P.CHAR_RAW_SENSOR_CONTROL, bytes([0x10, 0x02, 0x07]))
    await asyncio.sleep(1.2)
    assert starts() == 2, "deveria religar o stream"
    await band.stop_raw_sensor()
    fake._notify(P.CHAR_RAW_SENSOR_CONTROL, bytes([0x10, 0x02, 0x07]))
    await asyncio.sleep(1.2)
    assert starts() == 2, "depois de parar de proposito nao religa"
    print("stream bruto: religa sozinho quando a pulseira desliga, e respeita o stop: OK")

    # 2) auth classica (pulseira sem as caracteristicas 2021)
    band, fake, _ = await run(False)
    assert not band.protocol_2021
    print("classica: OK")

    # 3) chave errada deve falhar
    try:
        await run(True, mode="2021", wrong_key=True)
        raise AssertionError("deveria falhar")
    except C.AuthError:
        print("chave errada: recusada como esperado")

    # 4) roundtrip do chunked com varios MTUs e tamanhos
    for mtu in (23, 64, 247):
        for n in (1, 10, 17, 40, 200, 600):
            key = os.urandom(16)
            enc = P.Chunked2021Encoder(mtu=mtu, session_key=key, seq=12345)
            got = []
            dec = P.Chunked2021Decoder(session_key=key, on_payload=lambda t, p: got.append((t, p)))
            data = os.urandom(n)
            for ch in enc.encode(0x0090, data, encrypt=True):
                assert len(ch) <= mtu - 3
                dec.decode(ch)
            assert got == [(0x0090, data)]
    print("chunked 2021 roundtrip: OK")


if __name__ == "__main__":
    asyncio.run(main())
