#!/usr/bin/env python3
"""FC ao vivo SEM auth key, usando o broadcast de frequencia cardiaca da pulseira.

1. No Zepp Life / Mi Fit: Perfil -> Mi Smart Band 6 -> ative "Compartilhar frequencia cardiaca"
   (o nome muda entre versoes: "Heart rate data sharing" / "Discoverable").
2. Inicie um treino na pulseira ou deixe a FC continua ligada.
3. python tools/hr_broadcast.py --csv fc.csv
"""
import argparse
import asyncio
import csv
import time

from bleak import BleakClient, BleakScanner

HR_MEAS = "00002a37-0000-1000-8000-00805f9b34fb"


def parse(data: bytes) -> int:
    return int.from_bytes(data[1:3], "little") if data[0] & 0x01 else data[1]


async def main(args):
    dev = await (BleakScanner.find_device_by_address(args.address, timeout=15) if args.address else
                 BleakScanner.find_device_by_filter(lambda d, ad: bool(d.name) and "band 6" in d.name.lower(),
                                                    timeout=15))
    if dev is None:
        raise SystemExit("Pulseira nao encontrada: o broadcast de FC esta ligado?")
    fh = open(args.csv, "a", newline="") if args.csv else None
    w = csv.writer(fh) if fh else None

    def on_hr(_, data):
        bpm = parse(bytes(data))
        print(time.strftime("%H:%M:%S"), "FC", bpm)
        if w:
            w.writerow([time.time(), bpm]); fh.flush()

    async with BleakClient(dev) as client:
        await client.start_notify(HR_MEAS, on_hr)
        await asyncio.sleep(args.seconds)
    if fh:
        fh.close()


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--address"); ap.add_argument("--seconds", type=int, default=3600); ap.add_argument("--csv")
    asyncio.run(main(ap.parse_args()))
