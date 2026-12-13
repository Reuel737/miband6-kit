#!/usr/bin/env python3
"""Icone na bandeja do Windows (area "Mostrar icones ocultos") para o controle remoto da Mi Band 6.

Clique com o botao direito no icone para:
  - ligar/desligar a conexao com a pulseira
  - escolher o modo: Midia, Midia + gestos (flicks, chacoalho e volume pelo braco),
    Slides ou Macros (macros.json)
  - ver o status e abrir o log

Cores do icone: cinza = desligado, laranja = procurando/conectando, verde = conectado.
Enquanto estiver conectado, a pulseira nao fala com o celular: use "Desligar" para devolve-la.

Rodar sem janela de console:
  .venv\\Scripts\\pythonw.exe tools\\tray.py
Requer: pip install pystray pillow pynput
"""
import argparse
import asyncio
import json
import logging
import os
import sys
import threading
from types import SimpleNamespace

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import pystray  # noqa: E402
from PIL import Image, ImageDraw  # noqa: E402

import remote  # noqa: E402  (tools/remote.py: perfis e logica dos botoes)

STATE_FILE = os.path.expanduser("~/.miband6_tray.json")
LOG_FILE = os.path.expanduser("~/miband6_tray.log")
MACROS = os.path.join(ROOT, "macros.json")
MODES = {"media": "Mídia", "gestos": "Mídia + gestos", "slides": "Slides", "macro": "Macros"}
COLORS = {"off": (140, 140, 140), "busy": (240, 160, 40), "on": (40, 190, 90)}

log = logging.getLogger("tray")


def make_icon(color) -> Image.Image:
    """Desenha uma pulseira simples: tira vertical com a 'tela' colorida no meio."""
    img = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle((22, 0, 42, 64), radius=8, fill=(60, 60, 60, 255))
    d.rounded_rectangle((14, 14, 50, 50), radius=12, fill=(25, 25, 25, 255))
    d.rounded_rectangle((19, 19, 45, 45), radius=8, fill=color + (255,))
    return img


def load_state() -> dict:
    try:
        with open(STATE_FILE) as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def save_state(state: dict):
    try:
        with open(STATE_FILE, "w") as f:
            json.dump(state, f)
    except OSError:
        pass


class StatusHandler(logging.Handler):
    """Le as mensagens do remote.py para atualizar a cor e o texto do icone."""

    def __init__(self, app):
        super().__init__(logging.INFO)
        self.app = app

    def emit(self, record):
        msg = record.getMessage()
        if msg.startswith("procurando"):
            self.app.set_status("busy", "Procurando a pulseira...")
        elif msg.startswith("conectado"):
            self.app.set_status("busy", "Autenticando...")
        elif msg.startswith("pronto"):
            self.app.set_status("on", f"Conectado: modo {MODES[self.app.mode]}", toast=True)
        elif "desconectou" in msg or msg.startswith("erro"):
            self.app.set_status("busy", "Sem conexão, tentando de novo...")


class TrayApp:
    def __init__(self, cli):
        st = load_state()
        self.cli = cli
        self.mode = st.get("mode", "media")
        if self.mode not in MODES:  # modo que deixou de existir (ex.: o antigo "mouse")
            self.mode = "media"
        if self.mode == "macro" and not os.path.exists(MACROS):
            self.mode = "media"
        self.autostart = st.get("autoconnect", True) if not cli.no_connect else False
        self.status = "Desligado"
        self.color = "off"
        self.loop = asyncio.new_event_loop()
        self.task = None
        threading.Thread(target=self.loop.run_forever, daemon=True).start()
        self.icon = pystray.Icon("miband6", make_icon(COLORS["off"]), "Mi Band 6: desligado", menu=self.menu())

    # ---------------------------------------------------------------- menu
    def menu(self):
        def mode_item(m):
            enabled = m != "macro" or os.path.exists(MACROS)
            return pystray.MenuItem(MODES[m], lambda _i, _x: self.set_mode(m),
                                    checked=lambda _i: self.mode == m, radio=True, enabled=enabled)

        return pystray.Menu(
            pystray.MenuItem(lambda _i: self.status, None, enabled=False),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem(lambda _i: "Desligar" if self.running else "Ligar", self.toggle, default=True),
            pystray.MenuItem("Modo", pystray.Menu(*(mode_item(m) for m in MODES))),
            pystray.MenuItem("Conectar ao abrir", self.toggle_autoconnect, checked=lambda _i: self.autostart),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("Abrir log", lambda _i, _x: os.startfile(LOG_FILE)),
            pystray.MenuItem("Sair", self.quit),
        )

    @property
    def running(self) -> bool:
        return self.task is not None and not self.task.done()

    def set_status(self, color: str, text: str, toast: bool = False):
        self.color, self.status = color, text
        self.icon.icon = make_icon(COLORS[color])
        self.icon.title = f"Mi Band 6: {text}"[:127]
        self.icon.update_menu()
        if toast:
            try:
                self.icon.notify(text, "Mi Band 6")
            except Exception:  # noqa: BLE001
                pass

    # ------------------------------------------------------------- acoes
    def start(self):
        if self.running:
            return
        args = SimpleNamespace(profile=self.mode, config=MACROS, key=self.cli.key, address=self.cli.address,
                               auth=self.cli.auth)
        self.set_status("busy", "Iniciando...")

        async def guarded():
            try:
                await remote.main_async(args)
            except (asyncio.CancelledError, KeyboardInterrupt):
                raise
            except BaseException as e:  # noqa: BLE001  (SystemExit de load_key/macros nao pode matar o loop)
                raise RuntimeError(str(e) or type(e).__name__) from None

        def create():
            self.task = self.loop.create_task(guarded())
            self.task.add_done_callback(self._finished)
        self.loop.call_soon_threadsafe(create)

    def _finished(self, task):
        if not task.cancelled() and task.exception():
            log.error("parou com erro: %r", task.exception())
            self.set_status("off", f"Erro: {task.exception()}"[:60])
        else:
            self.set_status("off", "Desligado")

    def stop(self, wait: float = 10.0):
        if not self.running:
            return
        done = threading.Event()
        task = self.task
        task.add_done_callback(lambda _t: done.set())
        self.loop.call_soon_threadsafe(task.cancel)
        done.wait(wait)  # deixa o remote.py desconectar a pulseira

    def toggle(self, _icon=None, _item=None):
        if self.running:
            threading.Thread(target=self.stop, daemon=True).start()
        else:
            self.start()

    def set_mode(self, m: str):
        if m == self.mode:
            return
        self.mode = m
        save_state({"mode": self.mode, "autoconnect": self.autostart})
        if self.running:  # reinicia no novo modo
            def restart():
                self.stop()
                self.start()
            threading.Thread(target=restart, daemon=True).start()
        self.icon.update_menu()

    def toggle_autoconnect(self, _icon, _item):
        self.autostart = not self.autostart
        save_state({"mode": self.mode, "autoconnect": self.autostart})
        self.icon.update_menu()

    def quit(self, _icon, _item):
        self.stop()
        self.loop.call_soon_threadsafe(self.loop.stop)
        self.icon.stop()

    def run(self):
        def setup(icon):
            icon.visible = True
            if self.autostart:
                self.start()
        self.icon.run(setup)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--key"); ap.add_argument("--address")
    ap.add_argument("--auth", choices=["auto", "2021", "classic"], default="auto")
    ap.add_argument("--no-connect", action="store_true", help="nao conectar ao abrir")
    cli = ap.parse_args()
    handlers = [logging.FileHandler(LOG_FILE, encoding="utf-8")]
    if sys.stderr is not None:  # com pythonw nao ha console
        handlers.append(logging.StreamHandler())
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s",
                        handlers=handlers)
    app = TrayApp(cli)
    logging.getLogger().addHandler(StatusHandler(app))
    app.run()


if __name__ == "__main__":
    main()
