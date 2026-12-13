#!/usr/bin/env python3
"""Servidor HTTP minimo para o caminho via celular (Gadgetbridge/Notify + Tasker -> PC).

A pulseira continua conectada ao celular; o Tasker (ou o Notify, acao "HTTP request")
chama este servidor na rede local:

  GET http://IP_DO_PC:8765/key/right?token=SEGREDO      -> aperta seta direita
  GET http://IP_DO_PC:8765/key/ctrl+shift+m?token=...   -> atalho
  GET http://IP_DO_PC:8765/run/terminal?token=...       -> comando definido em COMMANDS

Rode: python tools/slide_server.py --token SEGREDO
Use sempre um token: qualquer pessoa na rede poderia apertar teclas no seu PC.
"""
import argparse
import hmac
import subprocess
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, unquote, urlparse

from pynput.keyboard import Controller, Key

kb = Controller()
COMMANDS = {  # edite a vontade
    "terminal": "x-terminal-emulator",
    "lock": "loginctl lock-session",
}
TOKEN = ""


def press(combo: str):
    keys = [getattr(Key, k) if hasattr(Key, k) else k for k in combo.split("+")]
    for k in keys:
        kb.press(k)
    for k in reversed(keys):
        kb.release(k)


class H(BaseHTTPRequestHandler):
    def do_GET(self):
        u = urlparse(self.path)
        token = parse_qs(u.query).get("token", [""])[0]
        if not hmac.compare_digest(token, TOKEN):
            self.send_error(403)
            return
        parts = [unquote(p) for p in u.path.strip("/").split("/")]
        try:
            if parts[0] == "key" and len(parts) == 2:
                press(parts[1])
            elif parts[0] == "run" and parts[1] in COMMANDS:
                subprocess.Popen(COMMANDS[parts[1]], shell=True)
            else:
                self.send_error(404)
                return
        except Exception as e:  # noqa: BLE001
            self.send_error(500, str(e))
            return
        self.send_response(200); self.end_headers(); self.wfile.write(b"ok")

    do_POST = do_GET


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--token", required=True); ap.add_argument("--port", type=int, default=8765)
    a = ap.parse_args()
    TOKEN = a.token
    print(f"Ouvindo na porta {a.port}")
    ThreadingHTTPServer(("0.0.0.0", a.port), H).serve_forever()
