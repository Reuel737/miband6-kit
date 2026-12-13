"""Cliente BLE assincrono para a Mi Band 6 (bleak).

Implementa:
  - autenticacao classica (AES-ECB) e o protocolo novo de 2021 (ECDH B-163 + sessao AES)
  - vibracao, notificacao de texto, estado de musica (para habilitar os botoes de musica)
  - frequencia cardiaca em tempo real, passos, bateria, informacoes do dispositivo
  - eventos da pulseira (botoes de musica, sono, tirou a pulseira, procurar celular...)
  - sonda experimental do stream bruto do acelerometro

Logica de protocolo portada do Gadgetbridge (AGPL-3.0). Nao testado em hardware pelo autor
deste kit: valide passo a passo com --verbose.
"""
import asyncio
import datetime as dt
import logging
import os
from typing import Awaitable, Callable, Optional, Union

from bleak import BleakClient, BleakScanner
from bleak.backends.device import BLEDevice

from . import ecdh_b163 as ecdh
from . import protocol as P

log = logging.getLogger("miband6")

Callback = Callable[[dict], Union[None, Awaitable[None]]]


class AuthError(RuntimeError):
    pass


async def find_band(name_hint: str = "Band 6", address: Optional[str] = None, timeout: float = 15.0) -> BLEDevice:
    """Procura a pulseira pelo endereco ou por parte do nome anunciado ("Mi Smart Band 6")."""
    if address:
        dev = await BleakScanner.find_device_by_address(address, timeout=timeout)
    else:
        dev = await BleakScanner.find_device_by_filter(
            lambda d, ad: bool(d.name) and name_hint.lower() in d.name.lower(), timeout=timeout)
    if dev is None:
        raise RuntimeError("Pulseira nao encontrada. Ela esta perto, carregada e desconectada do celular?")
    return dev


class MiBand6:
    def __init__(self, device: Union[str, BLEDevice], auth_key: Union[str, bytes], auth_mode: str = "auto",
                 on_event: Optional[Callback] = None, sync_time: bool = True):
        self.device = device
        self.sync_time = sync_time  # acerta o relogio da pulseira ao conectar, como o Gadgetbridge
        self.key = P.parse_auth_key(auth_key) if isinstance(auth_key, str) else auth_key
        self.auth_mode = auth_mode  # "auto" | "2021" | "classic"
        self.on_event = on_event
        self.client: Optional[BleakClient] = None
        self.protocol_2021 = False
        self.enc = P.Chunked2021Encoder()
        self.dec = P.Chunked2021Decoder(on_payload=self._on_2021_payload)
        self._auth_q: asyncio.Queue = asyncio.Queue()
        self._hr_cb: Optional[Callable[[int], None]] = None
        self._raw_cb: Optional[Callable[[dict], None]] = None
        self._hr_task: Optional[asyncio.Task] = None
        self._loop: Optional[asyncio.AbstractEventLoop] = None
        self._raw_keep = False
        self._raw_cmds: list = []

    # ------------------------------------------------------------------ conexao
    async def __aenter__(self):
        await self.connect()
        return self

    async def __aexit__(self, *exc):
        await self.disconnect()

    async def connect(self):
        self._loop = asyncio.get_running_loop()
        self._auth_q = asyncio.Queue()
        self.enc = P.Chunked2021Encoder()
        self.dec = P.Chunked2021Decoder(on_payload=self._on_2021_payload)
        self.client = BleakClient(self.device, timeout=20.0)
        await self.client.connect()
        log.info("conectado a %s", self.client.address)
        has_2021 = self._has(P.CHAR_CHUNKED_2021_WRITE) and self._has(P.CHAR_CHUNKED_2021_READ)
        await self._notify(P.CHAR_AUTH, self._on_auth)
        if has_2021:
            await self._notify(P.CHAR_CHUNKED_2021_READ, self._on_chunked_2021)
        mode = self.auth_mode
        if mode == "auto":
            mode = "2021" if has_2021 else "classic"
        try:
            if mode == "2021":
                await self._auth_2021()
            else:
                await self._auth_classic()
        except AuthError:
            if self.auth_mode == "auto" and mode == "2021":
                log.warning("auth 2021 falhou, tentando a classica")
                await self._auth_classic()
            else:
                raise
        await self._notify(P.CHAR_DEVICE_EVENT, self._on_device_event)
        log.info("autenticado (%s)", "2021" if self.protocol_2021 else "classico")
        if self.sync_time:
            try:
                await self.set_time()
            except Exception as e:  # noqa: BLE001  (nao impede o uso do resto)
                log.warning("nao consegui acertar o relogio: %s", e)

    async def disconnect(self):
        if self._hr_task:
            self._hr_task.cancel()
        if self.client and self.client.is_connected:
            await self.client.disconnect()

    def _has(self, uuid: str) -> bool:
        return self.client.services.get_characteristic(uuid) is not None

    async def _notify(self, uuid: str, handler):
        if self._has(uuid):
            await self.client.start_notify(uuid, handler)
        else:
            log.debug("caracteristica ausente: %s", uuid)

    async def _write(self, uuid: str, data: bytes, response: Optional[bool] = None):
        log.debug("-> %s %s", uuid[4:8], data.hex())
        await self.client.write_gatt_char(uuid, data, response=response)

    # ------------------------------------------------------------ autenticacao
    def _on_auth(self, _, data: bytearray):
        log.debug("<- auth %s", bytes(data).hex())
        self._auth_q.put_nowait(("classic", bytes(data)))

    async def _auth_classic(self):
        await self._write(P.CHAR_AUTH, bytes([P.AUTH_REQUEST_RANDOM, P.AUTH_BYTE]))
        kind, v = await asyncio.wait_for(self._auth_q.get(), 10)
        if not (v[0] == P.AUTH_RESPONSE and (v[1] & 0x0F) == P.AUTH_REQUEST_RANDOM and v[2] == P.AUTH_SUCCESS):
            raise AuthError(f"resposta inesperada ao pedir numero aleatorio: {v.hex()}")
        enc = P.aes_ecb_encrypt(v[3:19], self.key)
        await self._write(P.CHAR_AUTH, bytes([P.AUTH_SEND_ENCRYPTED, P.AUTH_BYTE]) + enc)
        kind, v = await asyncio.wait_for(self._auth_q.get(), 10)
        if v[0] == P.AUTH_RESPONSE and (v[1] & 0x0F) == P.AUTH_SEND_ENCRYPTED and v[2] == P.AUTH_SUCCESS:
            self.protocol_2021 = False
            return
        raise AuthError(f"auth classica recusada: {v.hex()} (chave errada?)")

    def _on_chunked_2021(self, _, data: bytearray):
        data = bytes(data)
        log.debug("<- chunk2021 %s", data.hex())
        if self.dec.decode(data):
            asyncio.ensure_future(self._write(P.CHAR_CHUNKED_2021_READ, self.dec.ack(), response=False))

    def _on_2021_payload(self, type_: int, payload: bytes):
        log.debug("<- payload2021 type=0x%04x %s", type_, payload.hex())
        if type_ == P.ENDPOINT_AUTH:
            self._auth_q.put_nowait(("2021", payload))

    async def _send_2021(self, type_: int, data: bytes, encrypt: bool):
        for chunk in self.enc.encode(type_, data, encrypt):
            await self._write(P.CHAR_CHUNKED_2021_WRITE, chunk, response=False)

    async def _auth_2021(self):
        priv = ecdh.generate_private()
        pub = ecdh.generate_public(priv)
        self.enc = P.Chunked2021Encoder(extended=True)
        self.dec.extended = True
        await self._send_2021(P.ENDPOINT_AUTH, bytes([0x04, 0x02, 0x00, 0x02]) + pub, encrypt=False)
        kind, p = await asyncio.wait_for(self._auth_q.get(), 10)
        if not (p[0] == P.AUTH_RESPONSE and p[1] == 0x04 and p[2] == P.AUTH_SUCCESS):
            raise AuthError(f"auth 2021: resposta inesperada {p.hex()}")
        remote_random, remote_pub = p[3:19], p[19:67]
        shared = ecdh.shared_secret(priv, remote_pub)
        session = bytes(shared[8 + i] ^ self.key[i] for i in range(16))
        self.enc.session_key = session
        self.enc.seq = int.from_bytes(shared[0:4], "little")
        self.dec.session_key = session
        cmd = bytes([0x05]) + P.aes_ecb_encrypt(remote_random, self.key) + P.aes_ecb_encrypt(remote_random, session)
        await self._send_2021(P.ENDPOINT_AUTH, cmd, encrypt=False)
        kind, p = await asyncio.wait_for(self._auth_q.get(), 10)
        if p[0] == P.AUTH_RESPONSE and p[1] == 0x05 and p[2] == P.AUTH_SUCCESS:
            self.protocol_2021 = True
            return
        raise AuthError(f"auth 2021 recusada: {p.hex()} (chave errada?)")

    # ------------------------------------------------------------- comandos
    async def write_chunked(self, type_: int, data: bytes):
        """Equivalente ao writeToChunked do Gadgetbridge."""
        if self.protocol_2021 and type_ > 0:
            encrypt = not (type_ == 1 and len(data) > 1 and data[1] == 2)
            await self._send_2021(P.ENDPOINT_COMPAT, bytes([0x00, 0x00, 0xC0 | type_, 0x00]) + data, encrypt)
        else:
            for chunk in P.chunk_old(type_, data):
                await self._write(P.CHAR_CHUNKED, chunk, response=False)

    async def vibrate(self, pulses: int = 1, on_ms: int = 400, off_ms: int = 300):
        """Vibra agora: `pulses` pulsos de on_ms, com off_ms entre eles."""
        on_off = []
        for i in range(max(1, pulses)):
            on_off += [on_ms, off_ms if i < pulses - 1 else 0]
        await self.vibrate_raw(on_off)

    async def vibrate_raw(self, on_off, kind: int = P.VIBRATION_APP_ALERTS):
        """Vibra uma sequencia ligado/desligado em ms (ate ~10 s), pelo "testar padrao" do Huami."""
        log.debug("-> vibracao %s", list(on_off))
        await self.write_chunked(P.CHUNKED_VIBRATION, P.encode_vibration(on_off, kind, test=True))

    async def set_vibration_pattern(self, kind: int, on_off):
        """Grava o padrao de vibracao de um tipo de alerta (P.VIBRATION_*) na pulseira."""
        await self.write_chunked(P.CHUNKED_VIBRATION, P.encode_vibration(on_off, kind, test=False))

    async def vibrate_alert_level(self, level: int = P.ALERT_VIBRATE_ONLY):
        """Caminho antigo (Immediate Alert 0x2A06), para pulseiras mais velhas. Nao vibra na Mi Band 6."""
        svc = self.client.services.get_service(P.SVC_IMMEDIATE_ALERT)
        char = svc.get_characteristic(P.CHAR_ALERT_LEVEL) if svc else P.CHAR_ALERT_LEVEL
        await self.client.write_gatt_char(char, bytes([level]), response=False)

    async def vibrate_pattern(self, pulses: int = 3, gap: float = 0.6):
        """Compatibilidade: pulsos de 0,4 s separados por `gap` s."""
        await self.vibrate(pulses, 400, int(gap * 1000))

    async def notify(self, title: str, body: str, app: str = "PC", icon: int = P.ICON_APP_11):
        """Mostra uma notificacao de texto na tela."""
        await self.write_chunked(0, P.encode_notification(title, body, app, icon))

    async def set_music(self, playing: bool = True, track: str = "Mi Band 6 Kit", artist: str = "", album: str = "",
                        position: int = 0, duration: int = 0):
        """Informa a musica (titulo, artista, play/pause, posicao e duracao em s) para a tela de musica."""
        await self.write_chunked(3, P.encode_music_state(playing, track, artist, album, position, duration))

    async def set_time(self, when: Optional[dt.datetime] = None):
        """Acerta o relogio da pulseira (Current Time 0x2A2B). Padrao: hora local do PC.

        Sem o celular, ninguem mais acerta a hora; com o relogio errado a pulseira pode achar
        que e madrugada e entrar no "nao perturbe" programado.
        """
        if not self._has(P.CHAR_CURRENT_TIME):
            log.debug("sem Current Time (0x2A2B); relogio nao acertado")
            return
        await self._write(P.CHAR_CURRENT_TIME, P.encode_current_time(when), response=True)

    async def get_time(self) -> dt.datetime:
        return P.parse_current_time(bytes(await self.client.read_gatt_char(P.CHAR_CURRENT_TIME)))

    async def battery(self) -> dict:
        return P.parse_battery(bytes(await self.client.read_gatt_char(P.CHAR_BATTERY)))

    async def info(self) -> dict:
        out = {}
        for name, uuid in (("firmware", P.CHAR_FIRMWARE_REV), ("hardware", P.CHAR_HARDWARE_REV),
                           ("serial", P.CHAR_SERIAL)):
            if self._has(uuid):
                out[name] = bytes(await self.client.read_gatt_char(uuid)).decode(errors="replace").strip("\0")
        if "firmware" not in out and self._has(P.CHAR_SOFTWARE_REV):
            # Mi Band 6: sem Firmware Revision (0x2A26); o firmware vem em Software Revision (0x2A28)
            out["firmware"] = bytes(await self.client.read_gatt_char(P.CHAR_SOFTWARE_REV)).decode(
                errors="replace").strip("\0")
        out["protocol"] = "2021" if self.protocol_2021 else "classic"
        return out

    async def realtime_steps(self, callback: Callable[[int], None]):
        def h(_, v):
            v = bytes(v)
            if len(v) >= 3:
                callback(int.from_bytes(v[1:3], "little"))
        await self.client.start_notify(P.CHAR_REALTIME_STEPS, h)

    async def start_heart_rate(self, callback: Callable[[int], None], keepalive: float = 12.0):
        """FC continua. Envia keep-alive periodico para a pulseira nao desligar o sensor."""
        self._hr_cb = callback
        await self.client.start_notify(P.CHAR_HR_MEASUREMENT, lambda _, v: callback(P.parse_heart_rate(bytes(v))))
        await self._write(P.CHAR_HR_CONTROL, P.HR_STOP_MANUAL)
        await self._write(P.CHAR_HR_CONTROL, P.HR_START_CONTINUOUS)

        async def keep():
            while True:
                await asyncio.sleep(keepalive)
                try:
                    await self._write(P.CHAR_HR_CONTROL, P.HR_KEEPALIVE)
                except Exception as e:  # noqa: BLE001
                    log.debug("keepalive falhou: %s", e)
        self._hr_task = asyncio.create_task(keep())

    async def stop_heart_rate(self):
        if self._hr_task:
            self._hr_task.cancel()
            self._hr_task = None
        await self._write(P.CHAR_HR_CONTROL, P.HR_STOP_CONTINUOUS)
        await self.client.stop_notify(P.CHAR_HR_MEASUREMENT)

    async def probe_raw_sensor(self, callback: Callable[[dict], None], variant: str = "zepp",
                               keep_alive: bool = False):
        """Liga o stream bruto do acelerometro (na Mi Band 6, so a variante 'zepp' funciona).

        A Mi Band 6 (fw V1.0.6.20) desliga o stream sozinha ~72 s depois de ligado e avisa com
        `10 02 07` no 0x0001; reenviar comandos antes disso nao adia o prazo. Com keep_alive=True o
        stream e religado assim que esse aviso chega (fica ~0,7 s sem dados a cada ~72 s).
        """
        if not (self._has(P.CHAR_RAW_SENSOR_CONTROL) and self._has(P.CHAR_RAW_SENSOR_DATA)):
            raise RuntimeError("caracteristicas de sensor bruto (0x0001/0x0002) nao existem nesta unidade")
        replies = []

        def on_ctrl(_, v):
            v = bytes(v)
            replies.append(v.hex())
            log.info("<- raw ctrl %s", v.hex())
            if self._raw_keep and len(v) >= 3 and v[0] == 0x10 and v[1] == 0x02 and v[2] != 0x01:
                log.info("stream bruto parou (status 0x%02x); religando", v[2])
                asyncio.ensure_future(self._raw_send_start())

        await self.client.start_notify(P.CHAR_RAW_SENSOR_CONTROL, on_ctrl)
        await self.client.start_notify(P.CHAR_RAW_SENSOR_DATA, lambda _, v: callback(P.parse_raw_sensor(bytes(v))))
        self._raw_cmds = P.RAW_SENSOR_ZEPP_START if variant == "zepp" else P.RAW_SENSOR_MB2_START
        self._raw_keep = keep_alive
        await self._raw_send_start()
        return replies

    async def _raw_send_start(self):
        for c in self._raw_cmds:
            await self._write(P.CHAR_RAW_SENSOR_CONTROL, c)
            await asyncio.sleep(0.3)

    async def stop_raw_sensor(self):
        self._raw_keep = False
        await self._write(P.CHAR_RAW_SENSOR_CONTROL, P.RAW_SENSOR_STOP)

    # ---------------------------------------------------------------- eventos
    def _on_device_event(self, _, data: bytearray):
        ev = P.parse_event(bytes(data))
        log.debug("evento %s", ev)
        if self.on_event:
            res = self.on_event(ev)
            if asyncio.iscoroutine(res):
                asyncio.ensure_future(res)


def load_key(cli_value: Optional[str] = None) -> str:
    """Le a auth key do argumento, da variavel MIBAND_AUTH_KEY ou do arquivo ~/.miband6_key."""
    if cli_value:
        return cli_value
    if os.environ.get("MIBAND_AUTH_KEY"):
        return os.environ["MIBAND_AUTH_KEY"]
    path = os.path.expanduser("~/.miband6_key")
    if os.path.exists(path):
        with open(path) as f:
            return f.read().strip()
    raise SystemExit("Informe a auth key: --key, variavel MIBAND_AUTH_KEY ou arquivo ~/.miband6_key")
