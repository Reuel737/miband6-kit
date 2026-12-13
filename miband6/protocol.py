"""Constantes e codificacao do protocolo Huami usado pela Mi Band 6.

Valores extraidos do Gadgetbridge (HuamiService, Huami2021Service, HuamiDeviceEvent,
Huami2021ChunkedEncoder/Decoder). Licenca: AGPL-3.0.
"""
import datetime as _dt
import struct
import zlib
from dataclasses import dataclass, field
from typing import Callable, Optional

from Crypto.Cipher import AES


def _huami(n: int) -> str:
    return f"{n:08x}-0000-3512-2118-0009af100700"


def _sig(n: int) -> str:
    return f"0000{n:04x}-0000-1000-8000-00805f9b34fb"


# ---- Servicos -------------------------------------------------------------
SVC_MIBAND = _sig(0xFEE0)
SVC_MIBAND2 = _sig(0xFEE1)
SVC_HEART_RATE = _sig(0x180D)
SVC_IMMEDIATE_ALERT = _sig(0x1802)
SVC_DEVICE_INFO = _sig(0x180A)

# ---- Caracteristicas ------------------------------------------------------
CHAR_RAW_SENSOR_CONTROL = _huami(0x0001)
CHAR_RAW_SENSOR_DATA = _huami(0x0002)
CHAR_CONFIGURATION = _huami(0x0003)
CHAR_BATTERY = _huami(0x0006)
CHAR_REALTIME_STEPS = _huami(0x0007)
CHAR_AUTH = _huami(0x0009)
CHAR_DEVICE_EVENT = _huami(0x0010)
CHAR_CHUNKED_2021_WRITE = _huami(0x0016)
CHAR_CHUNKED_2021_READ = _huami(0x0017)
CHAR_CHUNKED = _huami(0x0020)

CHAR_HR_MEASUREMENT = _sig(0x2A37)
CHAR_HR_CONTROL = _sig(0x2A39)
CHAR_ALERT_LEVEL = _sig(0x2A06)
CHAR_FIRMWARE_REV = _sig(0x2A26)
CHAR_HARDWARE_REV = _sig(0x2A27)
CHAR_SERIAL = _sig(0x2A25)
CHAR_SOFTWARE_REV = _sig(0x2A28)  # a Mi Band 6 guarda o firmware aqui (nao tem 0x2A26)
CHAR_CURRENT_TIME = _sig(0x2A2B)  # na Mi Band 6 fica dentro do servico FEE0

# ---- Autenticacao classica ------------------------------------------------
AUTH_SEND_KEY = 0x01
AUTH_REQUEST_RANDOM = 0x02
AUTH_SEND_ENCRYPTED = 0x03
AUTH_RESPONSE = 0x10
AUTH_SUCCESS = 0x01
AUTH_FAIL = 0x04
AUTH_BYTE = 0x08

# ---- Protocolo 2021 -------------------------------------------------------
ENDPOINT_AUTH = 0x0082
ENDPOINT_COMPAT = 0x0090

# ---- Frequencia cardiaca --------------------------------------------------
HR_CONTINUOUS = 0x01
HR_MANUAL = 0x02
HR_START_CONTINUOUS = bytes([0x15, HR_CONTINUOUS, 1])
HR_STOP_CONTINUOUS = bytes([0x15, HR_CONTINUOUS, 0])
HR_START_MANUAL = bytes([0x15, HR_MANUAL, 1])
HR_STOP_MANUAL = bytes([0x15, HR_MANUAL, 0])
HR_KEEPALIVE = bytes([0x16])  # herdado da MB2; mantem o modo continuo vivo

# ---- Vibracao (Immediate Alert) -------------------------------------------
ALERT_NONE = 0
ALERT_MESSAGE = 1
ALERT_PHONE_CALL = 2
ALERT_VIBRATE_ONLY = 3

# ---- Padroes de vibracao (chunked type 2, como no Gadgetbridge) -------------
# Na Mi Band 6 (fw V1.0.6.20) o Alert Level 0x2A06 nao vibra (com confirmacao: "Request Not Supported");
# o que vibra e o "testar padrao": 20 <tipo> <pares | 0x40 | 0x80 teste> <on,off em ms uint16 LE>...
VIBRATION_APP_ALERTS = 0x00
VIBRATION_INCOMING_CALL = 0x01
VIBRATION_INCOMING_SMS = 0x02
VIBRATION_GOAL = 0x04
VIBRATION_ALARM = 0x05
VIBRATION_IDLE_ALERTS = 0x06
VIBRATION_EVENT_REMINDER = 0x08
VIBRATION_FIND_BAND = 0x09
CHUNKED_VIBRATION = 2


def encode_vibration(on_off, kind: int = VIBRATION_APP_ALERTS, test: bool = True) -> bytes:
    """on_off: duracoes em ms alternando ligado/desligado. test=True vibra na hora sem gravar o padrao;
    test=False grava o padrao para aquele tipo de alerta."""
    on_off = [max(0, min(0xFFFF, int(t))) for t in on_off]
    if len(on_off) % 2:
        on_off.append(0)
    flag = (len(on_off) // 2) | 0x40 | (0x80 if test else 0)
    return bytes([0x20, kind, flag]) + b"".join(struct.pack("<H", t) for t in on_off)

# ---- Notificacoes ---------------------------------------------------------
ALERT_CATEGORY_CUSTOM_HUAMI = 0xFA  # -6 em Java
ALERT_CATEGORY_SMS = 0x05
ALERT_CATEGORY_EMAIL = 0x01
ICON_APP_11 = 11
ICON_TELEGRAM = 25
ICON_EMAIL = 34
ICON_WEATHER = 35
ICON_CALENDAR = 21
ICON_ALARM = 10

# ---- Stream bruto de sensores (usado no Zepp OS; nao confirmado na MB6) -----
RAW_SENSOR_ZEPP_START = [bytes([0x01, 0x03, 0x19]), bytes([0x01, 0x03, 0x00, 0x00, 0x00, 0x19]), bytes([0x02])]
RAW_SENSOR_MB2_START = [bytes([0x01, 0x01, 0x19]), bytes([0x02])]
RAW_SENSOR_STOP = bytes([0x03])

# ---- Eventos da pulseira (caracteristica 0x0010) ------------------------
EVENTS = {
    0x01: "fell_asleep",
    0x02: "woke_up",
    0x03: "steps_goal_reached",
    0x04: "button_pressed",
    0x06: "start_nonwear",
    0x07: "call_reject",
    0x08: "find_phone_start",
    0x09: "call_ignore",
    0x0A: "alarm_toggled",
    0x0B: "button_pressed_long",
    0x0E: "tick_30min",
    0x0F: "find_phone_stop",
    0x10: "silent_mode",
    0x14: "workout_starting",
    0x16: "mtu_request",
    0x1A: "alarm_changed",
    0xFE: "music_control",
}
MUSIC_EVENTS = {
    0x00: "play",
    0x01: "pause",
    0x03: "next",
    0x04: "previous",
    0x05: "volume_up",
    0x06: "volume_down",
    0xE0: "music_app_open",
    0xE1: "music_app_closed",
}

MUSIC_FLAG_STATE = 0x01
MUSIC_FLAG_ARTIST = 0x02
MUSIC_FLAG_ALBUM = 0x04
MUSIC_FLAG_TRACK = 0x08
MUSIC_FLAG_DURATION = 0x10


def aes_ecb_encrypt(data: bytes, key: bytes) -> bytes:
    return AES.new(key, AES.MODE_ECB).encrypt(data)


def aes_ecb_decrypt(data: bytes, key: bytes) -> bytes:
    return AES.new(key, AES.MODE_ECB).decrypt(data)


def parse_auth_key(text: str) -> bytes:
    """Aceita a chave como 32 caracteres hex, com ou sem 0x."""
    t = text.strip().lower()
    if t.startswith("0x"):
        t = t[2:]
    key = bytes.fromhex(t)
    if len(key) != 16:
        raise ValueError("a auth key deve ter 16 bytes (32 caracteres hex)")
    return key


def parse_event(value: bytes) -> dict:
    """Converte uma notificacao da caracteristica 0x0010 em dicionario legivel."""
    if not value:
        return {"event": "empty"}
    name = EVENTS.get(value[0], f"unknown_0x{value[0]:02x}")
    out = {"event": name, "raw": value.hex()}
    if value[0] == 0xFE and len(value) > 1:
        out["music"] = MUSIC_EVENTS.get(value[1], f"unknown_0x{value[1]:02x}")
    return out


def parse_heart_rate(value: bytes) -> int:
    """Heart Rate Measurement padrao do Bluetooth SIG."""
    if value[0] & 0x01:
        return struct.unpack_from("<H", value, 1)[0]
    return value[1]


def parse_battery(value: bytes) -> dict:
    out = {"level": value[1] if len(value) >= 2 else None}
    if len(value) >= 3:
        out["charging"] = value[2] == 1
    return out


def encode_current_time(when: Optional[_dt.datetime] = None) -> bytes:
    """Current Time (0x2A2B) no formato que a Mi Band 6 le e aceita (11 bytes).

    ano (uint16 LE), mes, dia, hora, minuto, segundo, dia da semana (1 = segunda),
    fracao 1/256 s, motivo do ajuste, fuso em quartos de hora (int8).
    """
    when = (when or _dt.datetime.now()).astimezone()
    off = when.utcoffset() or _dt.timedelta(0)
    tz_quarters = int(off.total_seconds() // 900) & 0xFF
    return when.year.to_bytes(2, "little") + bytes([
        when.month, when.day, when.hour, when.minute, when.second, when.isoweekday(), 0, 0, tz_quarters])


def parse_current_time(value: bytes) -> _dt.datetime:
    """Inverso de encode_current_time (ignora fracao e motivo; aplica o fuso se vier)."""
    year = int.from_bytes(value[0:2], "little")
    tz = None
    if len(value) >= 11:
        tz = _dt.timezone(_dt.timedelta(minutes=15 * struct.unpack_from("b", value, 10)[0]))
    return _dt.datetime(year, value[2], value[3], value[4], value[5], value[6], tzinfo=tz)


RAW_SENSOR_NAMES = {0: "accel", 1: "ppg"}


def parse_raw_sensor(value: bytes) -> dict:
    """Pacotes da caracteristica 0x0002, como observados numa Mi Band 6 (fw V1.0.6.20) com a variante zepp.

    tipo 0x00: aceleracao x,y,z int16 LE, ~10 amostras por pacote, ~25 Hz (+-4100 ~ 1 g)
    tipo 0x01: provavelmente PPG (sensor optico de FC), uint16 LE, 16 amostras por pacote, ~25 Hz
    tipo 0x07: carimbo de tempo do ultimo pacote de um sensor: indice, sensor (0=accel, 1=ppg),
               uint32 LE em ms
    """
    kind, idx = value[0], value[1]
    if kind == 0x00 and (len(value) - 2) % 6 == 0:
        samples = [struct.unpack_from("<hhh", value, i) for i in range(2, len(value), 6)]
        return {"type": "accel", "index": idx, "samples": samples}
    if kind == 0x01 and (len(value) - 2) % 2 == 0:
        samples = [struct.unpack_from("<H", value, i)[0] for i in range(2, len(value), 2)]
        return {"type": "ppg", "index": idx, "samples": samples}
    if kind == 0x07 and len(value) >= 7:
        sensor = value[2]
        return {"type": "timestamp", "index": idx, "sensor": RAW_SENSOR_NAMES.get(sensor, f"0x{sensor:02x}"),
                "ms": int.from_bytes(value[3:7], "little")}
    return {"type": f"0x{kind:02x}", "index": idx, "raw": value.hex()}


def encode_notification(title: str, body: str, app: str = "PC", icon: int = ICON_APP_11) -> bytes:
    """Payload de notificacao no formato da MB4/5/6 (com cabecalho extra de 4 bytes)."""
    message = (title[:32] + "\0" + body[:512]).encode("utf-8")
    message = message[: 230 - 7]
    suffix = ("\0" + (app or "UNKNOWN") + "\0").encode("utf-8")
    return bytes([ALERT_CATEGORY_CUSTOM_HUAMI, 0, 0, 0, 0, 1, icon]) + message + suffix


def encode_music_state(playing: bool, track: str = "", artist: str = "", album: str = "", position: int = 0,
                       duration: int = 0) -> bytes:
    flags = MUSIC_FLAG_STATE
    tail = b""
    for flag, text in ((MUSIC_FLAG_ARTIST, artist), (MUSIC_FLAG_ALBUM, album), (MUSIC_FLAG_TRACK, track)):
        if text:
            flags |= flag
            tail += text[:80].encode("utf-8") + b"\0"
    if duration:
        flags |= MUSIC_FLAG_DURATION
        tail += struct.pack("<H", duration)
    head = bytes([flags, 1 if playing else 0, 0]) + struct.pack("<H", position)
    return head + tail


def chunk_old(type_: int, data: bytes, mtu: int = 23) -> list:
    """Transferencia 'chunked' antiga (caracteristica 0x0020)."""
    max_len = mtu - 6
    chunks, count, remaining = [], 0, len(data)
    while remaining > 0:
        n = min(remaining, max_len)
        flags = 0
        if remaining <= max_len:
            flags |= 0x80
            if count == 0:
                flags |= 0x40
        elif count > 0:
            flags |= 0x40
        start = count * max_len
        chunks.append(bytes([0, flags | type_, count & 0xFF]) + data[start:start + n])
        remaining -= n
        count += 1
    return chunks


@dataclass
class Chunked2021Encoder:
    extended: bool = True
    mtu: int = 23
    session_key: Optional[bytes] = None
    seq: int = 0
    handle: int = 0

    def encode(self, type_: int, data: bytes, encrypt: bool) -> list:
        if encrypt and self.session_key is None:
            raise RuntimeError("sem chave de sessao para cifrar")
        self.handle = (self.handle + 1) & 0xFF
        length = len(data)
        header = 11 if self.extended else 10
        if self.extended and encrypt:
            msg_key = bytes(k ^ self.handle for k in self.session_key)
            enc_len = length + 8
            if enc_len % 16:
                enc_len += 16 - enc_len % 16
            buf = bytearray(enc_len)
            buf[:length] = data
            struct.pack_into("<I", buf, length, self.seq & 0xFFFFFFFF)
            self.seq += 1
            crc = zlib.crc32(bytes(buf[: length + 4])) & 0xFFFFFFFF
            struct.pack_into("<I", buf, length + 4, crc)
            data = aes_ecb_encrypt(bytes(buf), msg_key)
        chunks, count, pos = [], 0, 0
        remaining = len(data)
        while remaining > 0:
            max_chunk = self.mtu - 3 - header
            n = min(remaining, max_chunk)
            flags = 0x08 if encrypt else 0
            first = bytearray()
            if count == 0:
                flags |= 0x01
                first = struct.pack("<IH", length, type_)
            if remaining <= max_chunk:
                flags |= 0x06
            if self.extended:
                prefix = bytes([0x03, flags, 0, self.handle, count & 0xFF])
            else:
                prefix = bytes([0x03, flags, self.handle, count & 0xFF])
            chunks.append(prefix + bytes(first) + data[pos:pos + n])
            pos += n
            remaining -= n
            count += 1
            header = 5 if self.extended else 4
        return chunks


@dataclass
class Chunked2021Decoder:
    extended: bool = True
    session_key: Optional[bytes] = None
    on_payload: Optional[Callable[[int, bytes], None]] = None
    _handle: Optional[int] = None
    _type: int = 0
    _length: int = 0
    _buf: bytearray = field(default_factory=bytearray)
    last_handle: int = 0
    last_count: int = 0

    def decode(self, data: bytes) -> bool:
        """Processa um pedaco. Retorna True se a pulseira pediu ACK."""
        if not data or data[0] != 0x03:
            return False
        i = 1
        flags = data[i]; i += 1
        encrypted = bool(flags & 0x08)
        first = bool(flags & 0x01)
        last = bool(flags & 0x02)
        needs_ack = bool(flags & 0x04)
        if self.extended:
            i += 1
        handle = data[i]; i += 1
        if self._handle is not None and self._handle != handle:
            return False
        self.last_handle = handle
        self.last_count = data[i]; i += 1
        if first:
            self._length, self._type = struct.unpack_from("<IH", data, i)
            i += 6
            self._buf = bytearray()
            self._handle = handle
        self._buf += data[i:]
        if last:
            buf = bytes(self._buf)
            if encrypted:
                if self.session_key is None:
                    self._reset()
                    return False
                msg_key = bytes(k ^ handle for k in self.session_key)
                buf = aes_ecb_decrypt(buf, msg_key)[: self._length]
            t = self._type
            self._reset()
            if self.on_payload:
                self.on_payload(t, buf)
        return needs_ack

    def _reset(self):
        self._handle = None
        self._type = 0
        self._buf = bytearray()

    def ack(self) -> bytes:
        return bytes([0x04, 0x00, self.last_handle, 0x01, self.last_count])
