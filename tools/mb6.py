#!/usr/bin/env python3
"""Canivete da Mi Band 6.

Exemplos:
  python tools/mb6.py scan
  python tools/mb6.py info
  python tools/mb6.py vibrate --pulses 3
  python tools/mb6.py notify "Build" "Pipeline verde"
  python tools/mb6.py hr --seconds 120 --csv fc.csv
  python tools/mb6.py events
  python tools/mb6.py steps
  python tools/mb6.py raw-probe --variant zepp --seconds 20

A auth key vem de --key, da variavel MIBAND_AUTH_KEY ou do arquivo ~/.miband6_key.
"""
import argparse
import asyncio
import csv
import logging
import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from bleak import BleakScanner  # noqa: E402

from miband6 import MiBand6, find_band, load_key  # noqa: E402


async def cmd_scan(args):
    print("Procurando dispositivos BLE por 10 s...")
    found = await BleakScanner.discover(timeout=10, return_adv=True)
    for dev, adv in sorted(found.values(), key=lambda x: -x[1].rssi):
        mark = "  <== Mi Band?" if dev.name and "band" in dev.name.lower() else ""
        print(f"{dev.address}  RSSI {adv.rssi:4d}  {dev.name or '-'}{mark}")
        if mark and args.verbose:
            print("   servicos anunciados:", adv.service_uuids)


async def connect(args, on_event=None) -> MiBand6:
    dev = await find_band(address=args.address)
    band = MiBand6(dev, load_key(args.key), auth_mode=args.auth, on_event=on_event,
                   sync_time=not args.no_time_sync)
    await band.connect()
    return band


async def cmd_info(args):
    band = await connect(args)
    try:
        print(await band.info())
        print("relogio da pulseira:", (await band.get_time()).strftime("%d/%m/%Y %H:%M:%S %z"))
        print("bateria:", await band.battery())
    finally:
        await band.disconnect()


async def cmd_vibrate(args):
    band = await connect(args)
    try:
        await band.vibrate_pattern(args.pulses, args.gap)
    finally:
        await band.disconnect()


async def cmd_notify(args):
    band = await connect(args)
    try:
        await band.notify(args.title, args.body, app=args.app)
        await asyncio.sleep(1)
    finally:
        await band.disconnect()


async def cmd_hr(args):
    band = await connect(args)
    writer = None
    fh = None
    if args.csv:
        fh = open(args.csv, "a", newline="")
        writer = csv.writer(fh)

    def on_hr(bpm):
        ts = time.strftime("%H:%M:%S")
        print(f"{ts}  FC {bpm} bpm")
        if writer:
            writer.writerow([time.time(), bpm])
            fh.flush()

    try:
        await band.start_heart_rate(on_hr)
        await asyncio.sleep(args.seconds)
        await band.stop_heart_rate()
    finally:
        await band.disconnect()
        if fh:
            fh.close()


async def cmd_events(args):
    def on_event(ev):
        print(time.strftime("%H:%M:%S"), ev)

    band = await connect(args, on_event=on_event)
    try:
        await band.set_music(True, track=args.track)
        print("Abra a tela de musica na pulseira e toque nos botoes. Ctrl+C para sair.")
        while True:
            await asyncio.sleep(30)
            await band.set_music(True, track=args.track)  # mantem a tela de musica ativa
    finally:
        await band.disconnect()


async def cmd_steps(args):
    band = await connect(args)
    try:
        await band.realtime_steps(lambda s: print("passos:", s))
        await asyncio.sleep(args.seconds)
    finally:
        await band.disconnect()


async def cmd_raw_probe(args):
    band = await connect(args)
    n = 0

    def on_raw(d):
        nonlocal n
        n += 1
        print(d)

    try:
        replies = await band.probe_raw_sensor(on_raw, variant=args.variant)
        print("respostas de controle:", replies)
        print(f"Mexa o pulso por {args.seconds} s...")
        await asyncio.sleep(args.seconds)
        await band.stop_raw_sensor()
        print(f"{n} pacotes de dados brutos recebidos." if n else
              f"Nenhum dado bruto: tente --variant {'zepp' if args.variant == 'mb2' else 'mb2'} "
              "ou capture o HCI log do app oficial.")
    finally:
        await band.disconnect()


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--key", help="auth key (32 hex)")
    ap.add_argument("--address", help="endereco BLE (no macOS, o UUID que o scan mostra)")
    ap.add_argument("--auth", choices=["auto", "2021", "classic"], default="auto")
    ap.add_argument("--no-time-sync", action="store_true", help="nao acertar o relogio da pulseira ao conectar")
    ap.add_argument("-v", "--verbose", action="store_true")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("scan")
    sub.add_parser("info")
    p = sub.add_parser("vibrate"); p.add_argument("--pulses", type=int, default=1); p.add_argument("--gap", type=float, default=0.6)
    p = sub.add_parser("notify"); p.add_argument("title"); p.add_argument("body"); p.add_argument("--app", default="PC")
    p = sub.add_parser("hr"); p.add_argument("--seconds", type=int, default=60); p.add_argument("--csv")
    p = sub.add_parser("events"); p.add_argument("--track", default="Controle remoto")
    p = sub.add_parser("steps"); p.add_argument("--seconds", type=int, default=60)
    p = sub.add_parser("raw-probe"); p.add_argument("--variant", choices=["zepp", "mb2"], default="zepp"); p.add_argument("--seconds", type=int, default=15)
    args = ap.parse_args()
    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO, format="%(levelname)s %(message)s")
    fn = globals()["cmd_" + args.cmd.replace("-", "_")]
    try:
        asyncio.run(fn(args))
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
