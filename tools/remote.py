#!/usr/bin/env python3
"""Controle remoto: a tela de musica da Mi Band 6 vira controle do PC, sem celular.

Perfis:
  slides  -> proxima = seta direita, anterior = seta esquerda, play/pause = B (tela preta)
  media   -> teclas de midia do sistema (play/pause, faixa, volume)
  macro   -> macro pad com slots: anterior/proxima escolhem o slot (o nome aparece na
             pulseira como "titulo da musica"), play executa, a pulseira vibra para confirmar.
  gestos  -> como media, mais o acelerometro:
             flick do pulso p/ direita = proxima, p/ esquerda = anterior, chacoalhar = play/pause;
             volume sem clicar: levante o antebraco (mao p/ cima) e tombe-o p/ direita (sobe) ou
             p/ esquerda (desce), como limpador de para-brisa; abaixe o braco para sair.

O modo gestos liga o stream bruto do acelerometro, que gasta mais bateria da pulseira.

Exemplos:
  python tools/remote.py slides
  python tools/remote.py media
  python tools/remote.py macro --config macros.json
  python tools/remote.py gestos

macros.json (lista de slots):
  [{"name": "Abrir VS Code", "shell": "code"},
   {"name": "Mutar mic",     "keys": ["ctrl", "shift", "m"]},
   {"name": "Luz do quarto", "http": "http://homeassistant.local:8123/api/webhook/luz"}]

Desconecte a pulseira do celular (desligue o Bluetooth dele) antes de rodar.
"""
import argparse
import asyncio
import json
import logging
import os
import subprocess
import sys
import time
import urllib.request

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from miband6 import MiBand6, find_band, load_key  # noqa: E402
from miband6.motion import MotionTracker, VolumeKnob  # noqa: E402

try:
    from pynput.keyboard import Controller, Key
except ImportError:  # pynput e opcional
    Controller = Key = None

try:  # Windows: o que esta tocando (Spotify, navegador...) pelos controles de midia do sistema
    from winrt.windows.media.control import GlobalSystemMediaTransportControlsSessionManager as _MediaManager
except ImportError:  # opcional: pip install winrt-Windows.Media.Control
    _MediaManager = None

_PLAYING = 4  # GlobalSystemMediaTransportControlsSessionPlaybackStatus.PLAYING
_media_mgr = None


async def now_playing():
    """Titulo, artista, album e estado (tocando/pausado) da midia atual do Windows, ou None."""
    global _media_mgr
    if _MediaManager is None:
        return None
    try:
        if _media_mgr is None:
            _media_mgr = await _MediaManager.request_async()
        s = _media_mgr.get_current_session()
        if s is None:
            sessions = list(_media_mgr.get_sessions())
            s = next((x for x in sessions if int(x.get_playback_info().playback_status) == _PLAYING),
                     sessions[0] if sessions else None)
        if s is None:
            return None
        props = await s.try_get_media_properties_async()
        tl = s.get_timeline_properties()
        return {"track": props.title or "", "artist": props.artist or "", "album": props.album_title or "",
                "playing": int(s.get_playback_info().playback_status) == _PLAYING,
                "position": max(0, int(tl.position.total_seconds())),
                "duration": max(0, int(tl.end_time.total_seconds()))}
    except Exception as e:  # noqa: BLE001
        log.debug("nao consegui ler a midia do Windows: %s", e)
        return None

log = logging.getLogger("remote")
kb = Controller() if Controller else None


def press(*names):
    if kb is None:
        raise SystemExit("Instale o pynput: pip install pynput")
    keys = [getattr(Key, n) if hasattr(Key, n) else n for n in names]
    for k in keys:
        kb.press(k)
    for k in reversed(keys):
        kb.release(k)


PROFILES = {
    "slides": {"next": ("right",), "previous": ("left",), "play": ("b",), "pause": ("b",),
               "volume_up": ("page_down",), "volume_down": ("page_up",)},
    "media": {"next": ("media_next",), "previous": ("media_previous",), "play": ("media_play_pause",),
              "pause": ("media_play_pause",), "volume_up": ("media_volume_up",),
              "volume_down": ("media_volume_down",)},
}
PROFILES["gestos"] = PROFILES["media"]
MEDIA_LIKE = ("media", "gestos")
MOTION = ("gestos",)
GESTURE_KEYS = {"flick_right": "media_next", "flick_left": "media_previous", "shake": "media_play_pause"}


def run_action(slot: dict):
    if "keys" in slot:
        press(*slot["keys"])
    if "shell" in slot:
        subprocess.Popen(slot["shell"], shell=True)
    if "http" in slot:
        req = urllib.request.Request(slot["http"], method=slot.get("method", "POST"),
                                     data=slot.get("body", "").encode() or None)
        for k, v in slot.get("headers", {}).items():
            req.add_header(k, v)
        urllib.request.urlopen(req, timeout=5).read()


async def main_async(args):
    slots = []
    if args.profile == "macro":
        with open(args.config) as f:
            slots = json.load(f)
        if not slots:
            raise SystemExit("macros.json vazio")
    state = {"i": 0, "sent": None}
    band_ref = {}
    motion = {"tracker": None, "knob": VolumeKnob()}

    def on_raw(d):
        """Chamado a cada pacote do acelerometro (~2,5 por segundo, ~10 amostras cada)."""
        if d.get("type") != "accel":
            return
        tr = motion["tracker"]
        for sample in d["samples"]:
            for g in tr.feed(*sample):
                on_gesture(g)

    def on_gesture(g):
        if motion["knob"].active and g != "shake":  # chacoalho e inconfundivel: vale sempre
            log.info("gesto %s ignorado (volume pelo braco ligado)", g)
            return
        log.info("gesto: %s", g)
        press(GESTURE_KEYS[g])
        asyncio.ensure_future(refresh_soon())

    async def refresh_soon():
        await asyncio.sleep(0.6)  # da tempo do player trocar de faixa/estado
        await show_slot(force=True)

    async def motion_loop():
        """Converte a postura do braco em volume."""
        period = 0.05
        last = time.monotonic()
        while True:
            await asyncio.sleep(period)
            now = time.monotonic()
            dt, last = min(now - last, 0.2), now
            tr = motion["tracker"]
            if tr is None or tr.g is None:
                continue
            was = motion["knob"].active
            step = motion["knob"].step(tr.lean, tr.pitch, dt)
            if motion["knob"].active != was:
                log.info("volume pelo braco %s", "ligado" if motion["knob"].active else "desligado")
            if step:
                press("media_volume_up" if step > 0 else "media_volume_down")

    async def on_event(ev):
        band = band_ref["band"]
        action = ev.get("music")
        if ev["event"] != "music_control" or action in (None, "music_app_open", "music_app_closed"):
            if ev["event"] != "music_control":
                log.info("evento: %s", ev["event"])
            if action == "music_app_open":
                await show_slot()
            return
        log.info("botao: %s", action)
        if args.profile in PROFILES:
            keys = PROFILES[args.profile].get(action)
            if keys:
                press(*keys)
            if args.profile in MEDIA_LIKE:
                await asyncio.sleep(0.6)  # da tempo do player trocar de faixa/estado
                await show_slot(force=True)
            else:
                await band.set_music(True, track=f"{args.profile}: {action}")
            return
        # modo macro
        if action == "next":
            state["i"] = (state["i"] + 1) % len(slots)
            await show_slot()
        elif action == "previous":
            state["i"] = (state["i"] - 1) % len(slots)
            await show_slot()
        elif action in ("play", "pause"):
            slot = slots[state["i"]]
            try:
                await asyncio.to_thread(run_action, slot)
                await band.vibrate()
            except Exception as e:  # noqa: BLE001
                log.error("falha em %s: %s", slot["name"], e)
                await band.vibrate_pattern(3, 0.3)
            await show_slot()

    async def show_slot(force: bool = True):
        band = band_ref["band"]
        if args.profile == "macro":
            s = slots[state["i"]]
            await band.set_music(True, track=s["name"], artist=f"slot {state['i'] + 1}/{len(slots)}")
        elif args.profile in MEDIA_LIKE and _MediaManager is not None:
            np = await now_playing() or {"track": "Nada tocando", "artist": "", "album": "", "playing": False,
                                         "position": 0, "duration": 0}
            key = (np["track"], np["artist"], np["album"], np["playing"], np["duration"])
            if force or key != state["sent"]:
                state["sent"] = key
                log.debug("pulseira <- %s", np)
                await band.set_music(**np)
        else:
            await band.set_music(True, track=f"Modo {args.profile}")

    key = load_key(args.key)
    band = None
    try:
        while True:
            try:
                log.info("procurando a pulseira...")
                dev = await find_band(address=args.address)
                band = MiBand6(dev, key, auth_mode=args.auth, on_event=on_event)
                band_ref["band"] = band
                await band.connect()
                mtask = None
                if args.profile in MOTION:
                    motion["tracker"] = MotionTracker()
                    motion["knob"].reset()
                    await band.probe_raw_sensor(on_raw, variant="zepp", keep_alive=True)
                    mtask = asyncio.create_task(motion_loop())
                    log.info("acelerometro ligado")
                try:
                    await show_slot()
                    log.info("pronto: abra a tela de musica na pulseira (Ctrl+C para sair)")
                    ticks = 0
                    while band.client.is_connected:
                        await asyncio.sleep(1)
                        ticks += 1
                        if ticks % 20 == 0:
                            await show_slot()  # reenvia de tempos em tempos (mantem a tela de musica viva)
                        elif args.profile in MEDIA_LIKE:
                            await show_slot(force=False)  # so envia se a musica ou o play/pause mudou
                finally:
                    if mtask:
                        mtask.cancel()
                log.warning("desconectou; tentando de novo em 5 s")
            except asyncio.CancelledError:
                raise
            except Exception as e:  # noqa: BLE001
                log.warning("erro: %s; nova tentativa em 5 s", e)
            await asyncio.sleep(5)
    finally:
        if band is not None:
            try:
                if args.profile in MOTION and band.client and band.client.is_connected:
                    await band.stop_raw_sensor()  # desliga o stream (poupa bateria)
                await band.disconnect()  # libera a pulseira para o celular
            except Exception:  # noqa: BLE001
                pass


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("profile", choices=["slides", "media", "macro", "gestos"])
    ap.add_argument("--config", default="macros.json")
    ap.add_argument("--key"); ap.add_argument("--address")
    ap.add_argument("--auth", choices=["auto", "2021", "classic"], default="auto")
    ap.add_argument("-v", "--verbose", action="store_true")
    args = ap.parse_args()
    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO, format="%(levelname)s %(message)s")
    try:
        asyncio.run(main_async(args))
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
