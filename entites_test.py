#!/usr/bin/env python3
"""Crée un jeu d'entités factices dans un Home Assistant de test.

Une lampe et un thermomètre par pièce (area) déjà déclarée dans HA :
  · `input_boolean.test_<piece>`  : l'état réel, que la lampe pilote ;
  · `light.lampe_<piece>`         : lampe template, allumable depuis le panneau ;
  · `sensor.temperature_<piece>`  : thermomètre template, valeur fixe par pièce.

Idempotent : ce qui existe déjà est laissé tel quel. Aucune suppression.
À réserver à un HA de test, jamais la maison.

    ./entites_test.py --url http://homeassistant.local:8123 --token-file ~/ha.token
    ./entites_test.py --url ... --simuler          # montre ce qui serait créé
"""

from __future__ import annotations

import argparse
import asyncio
import json
import pathlib
import sys
import unicodedata
import urllib.error
import urllib.request

try:
    import websockets
except ImportError:  # pragma: no cover
    sys.exit("pip install websockets")

# Valeurs fixes par pièce, pour que le plan ne montre pas 9 fois la même chose.
TEMPERATURES = [19.5, 18.0, 20.5, 21.0, 17.5, 22.0, 16.5, 19.0, 20.0]


def slug(nom: str) -> str:
    """« Chambre enfants » → chambre_enfants ; « Salle d'eau » → salle_d_eau.

    Les accents sont retirés (NFKD) : Home Assistant ne les garde pas dans un
    entity_id, et un slug accentué produirait un identifiant introuvable.
    """
    n = unicodedata.normalize("NFKD", nom.lower())
    n = "".join(c for c in n if not unicodedata.combining(c))
    out = []
    for ch in n:
        if ch.isalnum():
            out.append(ch)
        elif out and out[-1] != "_":
            out.append("_")
    return "".join(out).strip("_")


class HA:
    def __init__(self, url: str, token: str):
        self.url = url.rstrip("/")
        self.token = token
        self.ws = None
        self.id = 0

    async def connecter(self):
        self.ws = await websockets.connect(
            self.url.replace("https://", "wss://").replace("http://", "ws://")
            + "/api/websocket",
            max_size=2**22,
        )
        json.loads(await self.ws.recv())
        await self.ws.send(json.dumps({"type": "auth", "access_token": self.token}))
        rep = json.loads(await self.ws.recv())
        if rep.get("type") != "auth_ok":
            raise RuntimeError(f"authentification refusée : {rep.get('type')}")

    async def cmd(self, message: dict):
        self.id += 1
        await self.ws.send(json.dumps({**message, "id": self.id}))
        while True:
            r = json.loads(await self.ws.recv())
            if r.get("id") != self.id:
                continue
            if not r.get("success"):
                raise RuntimeError(f"{message['type']} : {r.get('error')}")
            return r.get("result")

    def rest(self, chemin: str, corps: dict | None = None):
        data = json.dumps(corps).encode() if corps is not None else None
        req = urllib.request.Request(
            self.url + chemin,
            data=data,
            method="POST" if data else "GET",
            headers={
                "Authorization": f"Bearer {self.token}",
                "Content-Type": "application/json",
            },
        )
        try:
            # Script de test lancé à la main : l'adresse vient de l'option --url.
            with urllib.request.urlopen(req, timeout=15) as r:  # nosec B310
                return json.loads(r.read().decode())
        except urllib.error.HTTPError as exc:
            corps = exc.read().decode(errors="replace")[:400]
            raise RuntimeError(f"HTTP {exc.code} sur {chemin} : {corps}") from exc


async def creer(ha: HA, url: str, token: str, simuler: bool) -> None:
    areas = await ha.cmd({"type": "config/area_registry/list"})
    areas = sorted(areas, key=lambda a: (a.get("name") or "").lower())
    entites = {e["entity_id"] for e in await ha.cmd({"type": "config/entity_registry/list"})}
    print(f"{len(areas)} pièce(s) déclarée(s) : {', '.join(a['name'] for a in areas)}")

    # 1. les états réels : un input_boolean par pièce
    for i, a in enumerate(areas):
        s = slug(a["name"])
        eid = f"input_boolean.test_{s}"
        if eid in entites:
            print(f"  = {eid} existe")
            continue
        print(f"  + {eid}")
        if not simuler:
            await ha.cmd({"type": "input_boolean/create", "name": f"Test {a['name']}"})

    # 2. les lampes template (pilotées par l'input_boolean)
    for a in areas:
        s = slug(a["name"])
        eid = f"light.lampe_{s}"
        if eid in entites:
            print(f"  = {eid} existe")
            continue
        print(f"  + {eid}")
        if simuler:
            continue
        flow = ha.rest("/api/config/config_entries/flow", {"handler": "template"})
        fid = flow["flow_id"]
        ha.rest(f"/api/config/config_entries/flow/{fid}", {"next_step_id": "light"})
        cible = f"input_boolean.test_{s}"
        corps = {
            "name": f"Lampe {a['name']}",
            "state": "{{ is_state('%s', 'on') }}" % cible,
            "turn_on": [{"action": "input_boolean.turn_on", "target": {"entity_id": cible}}],
            "turn_off": [{"action": "input_boolean.turn_off", "target": {"entity_id": cible}}],
        }
        try:
            ha.rest(f"/api/config/config_entries/flow/{fid}", corps)
        except urllib.error.HTTPError as exc:
            # HA < 2024.8 nomme encore la clé « service »
            if exc.code != 400:
                raise
            corps["turn_on"] = [{"service": "input_boolean.turn_on", "target": {"entity_id": cible}}]
            corps["turn_off"] = [{"service": "input_boolean.turn_off", "target": {"entity_id": cible}}]
            ha.rest(f"/api/config/config_entries/flow/{fid}", corps)

    # 3. les thermomètres template (valeur fixe, différente par pièce)
    for i, a in enumerate(areas):
        s = slug(a["name"])
        eid = f"sensor.temperature_{s}"
        if eid in entites:
            print(f"  = {eid} existe")
            continue
        print(f"  + {eid}")
        if simuler:
            continue
        flow = ha.rest("/api/config/config_entries/flow", {"handler": "template"})
        fid = flow["flow_id"]
        ha.rest(f"/api/config/config_entries/flow/{fid}", {"next_step_id": "sensor"})
        ha.rest(
            f"/api/config/config_entries/flow/{fid}",
            {
                "name": f"Température {a['name']}",
                "state": "{{ %.1f }}" % TEMPERATURES[i % len(TEMPERATURES)],
                "device_class": "temperature",
                "state_class": "measurement",
                "unit_of_measurement": "°C",
            },
        )

    # 4. ranger chaque entité dans sa pièce (le registre, pas le YAML)
    await asyncio.sleep(2)
    entites = {e["entity_id"]: e for e in await ha.cmd({"type": "config/entity_registry/list"})}
    rangees = 0
    for a in areas:
        s = slug(a["name"])
        for eid in (f"input_boolean.test_{s}", f"light.lampe_{s}", f"sensor.temperature_{s}"):
            e = entites.get(eid)
            if not e or e.get("area_id") == a["area_id"]:
                continue
            if simuler:
                print(f"  ~ {eid} → {a['name']}")
                continue
            await ha.cmd(
                {
                    "type": "config/entity_registry/update",
                    "entity_id": eid,
                    "area_id": a["area_id"],
                }
            )
            rangees += 1
    print(f"{rangees} entité(s) rangée(s) dans une pièce.")


async def complet(ha: "HA", simuler: bool) -> None:
    """Un jeu d'entités pour couvrir les cartes restantes.

    Chaque valeur pilotable passe par un helper (input_number / input_select /
    input_boolean) : on peut donc la changer depuis HA et voir le panneau réagir
    en push, sans recharger.
    """
    reg = {e["entity_id"]: e for e in await ha.cmd({"type": "config/entity_registry/list"})}

    def a(eid: str) -> bool:
        return eid in reg

    async def helper(message: dict) -> None:
        if simuler:
            return
        try:
            await ha.cmd(message)
        except RuntimeError as exc:
            if "already" not in str(exc).lower():
                raise

    def template(step: str, data: dict) -> None:
        if simuler:
            return
        flow = ha.rest("/api/config/config_entries/flow", {"handler": "template"})
        fid = flow["flow_id"]
        ha.rest(f"/api/config/config_entries/flow/{fid}", {"next_step_id": step})
        ha.rest(f"/api/config/config_entries/flow/{fid}", data)

    # --- énergie : deux valeurs pilotables + un compteur -------------------
    if not a("sensor.puissance_maison"):
        print("  + sensor.puissance_maison")
        await helper({"type": "input_number/create", "name": "Puissance test",
                      "min": 0, "max": 6000, "step": 10, "initial": 850,
                      "unit_of_measurement": "W"})
        template("sensor", {
            "name": "Puissance maison",
            "state": "{{ states('input_number.puissance_test') }}",
            "device_class": "power", "state_class": "measurement",
            "unit_of_measurement": "W",
        })
    if not a("sensor.puissance_solaire"):
        print("  + sensor.puissance_solaire")
        await helper({"type": "input_number/create", "name": "Solaire test",
                      "min": 0, "max": 4000, "step": 10, "initial": 1200,
                      "unit_of_measurement": "W"})
        template("sensor", {
            "name": "Puissance solaire",
            "state": "{{ states('input_number.solaire_test') }}",
            "device_class": "power", "state_class": "measurement",
            "unit_of_measurement": "W",
        })
    if not a("sensor.energie_jour"):
        print("  + sensor.energie_jour")
        template("sensor", {
            "name": "Énergie jour",
            "state": "{{ 12.4 }}",
            "device_class": "energy", "state_class": "total_increasing",
            "unit_of_measurement": "kWh",
        })

    # --- tempo -------------------------------------------------------------
    if not a("sensor.tempo_couleur"):
        print("  + sensor.tempo_couleur")
        await helper({"type": "input_select/create", "name": "Tempo test",
                      "options": ["Bleu", "Blanc", "Rouge"], "initial": "Blanc"})
        template("sensor", {"name": "Tempo couleur",
                            "state": "{{ states('input_select.tempo_test') }}"})
        template("sensor", {"name": "Tempo tarif actuel", "state": "{{ 0.1921 }}"})

    # --- prise pilotable ---------------------------------------------------
    if not a("switch.prise_test"):
        print("  + switch.prise_test")
        await helper({"type": "input_boolean/create", "name": "Prise test"})
        template("switch", {
            "name": "Prise test",
            "value_template": "{{ is_state('input_boolean.test_prise', 'on') }}",
            "turn_on": [{"action": "input_boolean.turn_on",
                         "target": {"entity_id": "input_boolean.test_prise"}}],
            "turn_off": [{"action": "input_boolean.turn_off",
                          "target": {"entity_id": "input_boolean.test_prise"}}],
        })

    # --- devoirs / moyennes (le nom porte « Pronote <élève> ») ---------------
    # Les suffixes « homework » / « overall average » donnent les entity_id que
    # le panneau attend (sensor.pronote_eleve1_homework, …).
    if not a("sensor.pronote_eleve1_homework"):
        print("  + capteurs Pronote factices")
        template("sensor", {"name": "Pronote Eleve1 homework", "state": "{{ 3 }}"})
        template("sensor", {"name": "Pronote Eleve1 overall average", "state": "{{ 13.5 }}"})

    # --- agenda / école : un vrai calendrier local + un événement ----------
    if not a("calendar.emploi_du_temps_test"):
        print("  + calendar.emploi_du_temps_test")
        if not simuler:
            flow = ha.rest("/api/config/config_entries/flow", {"handler": "local_calendar"})
            ha.rest(f"/api/config/config_entries/flow/{flow['flow_id']}",
                    {"calendar_name": "Emploi du temps test"})
            import datetime as _dt
            debut = _dt.datetime.now().replace(hour=9, minute=0, second=0, microsecond=0)
            ha.rest("/api/services/calendar/create_event", {
                "entity_id": "calendar.emploi_du_temps_test",
                "summary": "Cours de test",
                "start_date_time": debut.isoformat(),
                "end_date_time": (debut + _dt.timedelta(hours=2)).isoformat(),
            })

    # --- météo -------------------------------------------------------------
    if not a("weather.meteo_test"):
        print("  + weather.meteo_test")
        template("weather", {
            "name": "Météo test",
            "condition": "{{ 'partlycloudy' }}",
            "humidity": "{{ 65 }}",
            "temperature": "{{ 12.5 }}",
            "temperature_unit": "°C",
        })

    # --- médias ------------------------------------------------------------
    if not a("media_player.tv_test"):
        print("  + media_player.tv_test")
        template("media_player", {"name": "TV test", "state": "{{ 'off' }}"})

    # --- aspirateur --------------------------------------------------------
    if not a("vacuum.robot_test"):
        print("  + vacuum.robot_test")
        await helper({"type": "input_boolean/create", "name": "Robot test"})
        template("vacuum", {
            "name": "Robot test",
            "state": "{{ 'docked' if is_state('input_boolean.test_robot', 'on') else 'off' }}",
            "start": [{"action": "input_boolean.turn_on",
                       "target": {"entity_id": "input_boolean.test_robot"}}],
        })

    # --- climat ------------------------------------------------------------
    if not a("climate.clim_test"):
        print("  + climate.clim_test")
        await helper({"type": "input_boolean/create", "name": "Clim test"})
        template("climate", {
            "name": "Clim test",
            # hvac_modes attend un TEMPLATE qui rend une liste, pas une liste JSON
            "hvac_modes": "{{ ['off', 'cool'] }}",
            "hvac_mode": "{{ 'cool' if is_state('input_boolean.test_clim', 'on') else 'off' }}",
            "current_temperature": "{{ 21.5 }}",
            "set_hvac_mode": [{"action": "input_boolean.turn_on",
                               "target": {"entity_id": "input_boolean.test_clim"}}],
        })

    # --- véhicule : batterie + état de charge sur le MÊME appareil ---------
    if not a("sensor.vehicule_test_batterie"):
        print("  + véhicule test (batterie + charge)")
        await helper({"type": "input_boolean/create", "name": "Vehicule test charge"})
        template("sensor", {
            "name": "Vehicule test batterie",
            "state": "{{ 64 }}",
            "device_class": "battery", "state_class": "measurement",
            "unit_of_measurement": "%",
        })
        if not simuler:
            import time as _t
            _t.sleep(1.5)
            reg2 = {e["entity_id"]: e for e in await ha.cmd({"type": "config/entity_registry/list"})}
            dev = (reg2.get("sensor.vehicule_test_batterie") or {}).get("device_id")
            donnees = {
                "name": "Vehicule test charge",
                "state": "{{ is_state('input_boolean.test_vehicule_test_charge', 'on') }}",
                "device_class": "battery_charging",
            }
            if dev:
                donnees["device_id"] = dev
            template("binary_sensor", donnees)


    # --- caméra : non créée automatiquement --------------------------------
    # Le flux « generic » exige une image réellement joignable par HA et sa
    # validation est capricieuse ; la carte Caméras reste donc indisponible sur
    # un lab sans caméra. C'est le seul cas non couvert par ce jeu de test.


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description="Entités factices pour HA de test")
    p.add_argument("--url", default="http://homeassistant.local:8123")
    p.add_argument("--token-file", default="~/ha.token")
    p.add_argument("--simuler", action="store_true")
    p.add_argument(
        "--complet",
        action="store_true",
        help="ajoute aussi un capteur pour chaque carte (énergie, tempo, météo, agenda…)",
    )
    args = p.parse_args(argv)

    token = pathlib.Path(args.token_file).expanduser().read_text().strip()
    if not token:
        sys.exit("jeton vide")

    ha = HA(args.url, token)

    async def run():
        await ha.connecter()
        await creer(ha, args.url, token, args.simuler)
        if args.complet:
            await complet(ha, args.simuler)

    asyncio.run(run())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
