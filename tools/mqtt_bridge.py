#!/usr/bin/env python3
"""Ponte Mi Band 6 <-> MQTT com auto-descoberta do Home Assistant.

Publica:
  miband6/heart_rate   (bpm, ~1 Hz)          -> sensor no HA
  miband6/battery      (%)                   -> sensor no HA
  miband6/event        (JSON de cada evento) -> gatilho de automacao
Assina:
  miband6/notify       payload JSON {"title": "...", "body": "..."} ou texto puro
  miband6/vibrate      payload = numero de pulsos (ex.: "3")

Exemplo:
  python tools/mqtt_bridge.py --broker 192.168.0.10 --user ha --password segredo

No HA: Configuracoes -> Dispositivos -> MQTT; o "Mi Band 6" aparece sozinho.
Automacao de exemplo: gatilho MQTT em miband6/event com payload contendo "fell_asleep".
"""
import argparse
import asyncio
import json
import logging
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from miband6 import MiBand6, find_band, load_key  # noqa: E402

try:
    import paho.mqtt.client as mqtt
except ImportError:
    raise SystemExit("Instale: pip install paho-mqtt")

log = logging.getLogger("bridge")
BASE = "miband6"
DEVICE = {"identifiers": ["miband6_kit"], "name": "Mi Band 6", "manufacturer": "Xiaomi", "model": "Mi Smart Band 6"}


def discovery(cli: "mqtt.Client"):
    sensors = {
        "heart_rate": {"name": "Frequencia cardiaca", "unit_of_measurement": "bpm", "icon": "mdi:heart-pulse",
                       "state_class": "measurement"},
        "battery": {"name": "Bateria", "unit_of_measurement": "%", "device_class": "battery"},
    }
    for key, cfg in sensors.items():
        cfg.update({"state_topic": f"{BASE}/{key}", "unique_id": f"miband6_{key}", "device": DEVICE})
        cli.publish(f"homeassistant/sensor/miband6/{key}/config", json.dumps(cfg), retain=True)
    trig = {"automation_type": "trigger", "topic": f"{BASE}/event", "type": "action", "subtype": "event",
            "device": DEVICE, "value_template": "{{ value_json.music or value_json.event }}"}
    cli.publish("homeassistant/device_automation/miband6/event/config", json.dumps(trig), retain=True)


async def main_async(args):
    loop = asyncio.get_running_loop()
    inbox: asyncio.Queue = asyncio.Queue()
    cli = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id="miband6-bridge")
    if args.user:
        cli.username_pw_set(args.user, args.password)

    def on_connect(c, *_):
        c.subscribe([(f"{BASE}/notify", 0), (f"{BASE}/vibrate", 0)])
        discovery(c)
        log.info("MQTT conectado")

    def on_message(c, userdata, msg):
        loop.call_soon_threadsafe(inbox.put_nowait, (msg.topic, msg.payload.decode(errors="replace")))

    cli.on_connect = on_connect
    cli.on_message = on_message
    cli.connect(args.broker, args.port)
    cli.loop_start()

    def on_event(ev):
        cli.publish(f"{BASE}/event", json.dumps(ev))

    dev = await find_band(address=args.address)
    while True:
        band = MiBand6(dev, load_key(args.key), auth_mode=args.auth, on_event=on_event)
        try:
            await band.connect()
            await band.start_heart_rate(lambda bpm: cli.publish(f"{BASE}/heart_rate", bpm))
            while band.client.is_connected:
                cli.publish(f"{BASE}/battery", (await band.battery())["level"])
                try:
                    topic, payload = await asyncio.wait_for(inbox.get(), 60)
                except asyncio.TimeoutError:
                    continue
                if topic.endswith("/notify"):
                    try:
                        d = json.loads(payload)
                        await band.notify(d.get("title", "HA"), d.get("body", ""), app="Home")
                    except json.JSONDecodeError:
                        await band.notify("Home Assistant", payload, app="Home")
                elif topic.endswith("/vibrate"):
                    await band.vibrate_pattern(int(payload or 1))
        except Exception as e:  # noqa: BLE001
            log.warning("erro: %s; reconectando em 10 s", e)
        finally:
            await band.disconnect()
        await asyncio.sleep(10)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--broker", required=True); ap.add_argument("--port", type=int, default=1883)
    ap.add_argument("--user"); ap.add_argument("--password")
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
