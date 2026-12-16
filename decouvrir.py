#!/usr/bin/env python3
"""Découverte d'une installation Home Assistant - lecture seule.

But : savoir, avant de construire quoi que ce soit, ce qu'un Home Assistant
donné contient réellement - pièces, lampes, thermomètres, calendriers, caméras,
solaire, Tempo, Pronote - et quelles cartes d'un panneau mural sont possibles.

N'ÉCRIT RIEN dans Home Assistant. Aucun appel de service, aucun POST.
Le jeton n'est jamais affiché ni journalisé.

Usage :
    ./decouvrir.py --url http://homeassistant.local:8123 --token-file ~/ha.token
    ./decouvrir.py --json > decouverte.json
    HA_URL=... HA_TOKEN=... ./decouvrir.py
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import pathlib
import re
import sys
import unicodedata
from collections import Counter, defaultdict
from typing import Any

try:
    import websockets
except ImportError:  # pragma: no cover
    sys.exit("Le module 'websockets' est requis : pip install websockets")

VERSION = "1.0.0-beta"

# --------------------------------------------------------------------------
# Heuristiques de classement
# --------------------------------------------------------------------------

# Sondes techniques qui remontent une température sans décrire une pièce.
RE_SYSTEME = re.compile(
    r"slzb|cpu|puce|chip|processor|processeur|uptime|signal|"
    r"temperature_interne|systeme|système|board|soc\b",
    re.I,
)

# Un interrupteur n'est proposé comme « prise / lampe » que sur ces mots.
RE_PRISE = re.compile(r"\b(prise|socket|plug|interrupteur|lampe|light)\b", re.I)
# Bruit connu : clés Zigbee, routeurs, et « reprise » (faux ami de « prise »).
RE_EXCLU_SWITCH = re.compile(r"slzb|zigbee2mqtt|reprise|routeur|box\b", re.I)

RE_SOLAIRE = re.compile(r"solar|solaire|photovolta|\bpv\b|solcast", re.I)
RE_TEMPO = re.compile(r"tempo", re.I)
RE_TEMPO_COULEUR = re.compile(r"couleur", re.I)
RE_PRONOTE = re.compile(r"pronote", re.I)
RE_ECOLE = re.compile(r"ecole|école|emploi|school|pronote", re.I)
RE_CHARGE = re.compile(r"charging|charge|en_charge|plug", re.I)
# Une « caméra » de robot aspirateur est une carte, pas une caméra de surveillance.
RE_CARTE_ROBOT = re.compile(r"\bcarte\b|\bmap\b|plan de|enregistrée", re.I)

# Domaines qu'on sait présenter en carte.
FAMILLES_SIMPLES = {
    "calendar": "calendriers",
    "camera": "cameras",
    "weather": "meteo",
    "climate": "climats",
    "vacuum": "aspirateurs",
    "media_player": "medias",
    "person": "personnes",
    "device_tracker": "suivis",
    "cover": "volets",
    "lock": "serrures",
}


def nom_lisible(entite: dict, etat: dict | None) -> str:
    """Nom affichable : friendly_name de l'état, sinon nom du registre, sinon id."""
    if etat:
        n = (etat.get("attributes") or {}).get("friendly_name")
        if n:
            return n
    n = entite.get("name") or entite.get("original_name")
    if n:
        return n
    return entite["entity_id"].split(".", 1)[1].replace("_", " ")


def est_systeme(entite_id: str, nom: str) -> bool:
    return bool(RE_SYSTEME.search(f"{entite_id} {nom}"))


def est_groupe_lumiere(etat: dict | None) -> bool:
    """Un groupe de lampes expose la liste de ses membres dans ses attributs."""
    if not etat:
        return False
    return isinstance((etat.get("attributes") or {}).get("entity_id"), list)


def _prefixe_entite(eid: str) -> str:
    """« sensor.voiture_batterie » → « voiture » : le nom commun d'un véhicule.

    Sert de repli quand une intégration expose batterie et état de charge sans
    créer d'appareil (beaucoup d'intégrations de voiture).
    """
    base = eid.split(".", 1)[1]
    for suffixe in (
        "_battery_level",
        "_battery",
        "_batterie",
        "_charging",
        "_charge",
        "_level",
        "_soc",
        "_state",
    ):
        if base.endswith(suffixe):
            return base[: -len(suffixe)]
    return base


def est_prise_ou_lampe(entite_id: str, nom: str) -> bool:
    if RE_EXCLU_SWITCH.search(f"{entite_id} {nom}"):
        return False
    return bool(RE_PRISE.search(f"{entite_id} {nom}"))


# --------------------------------------------------------------------------
# Analyse (pure : aucune I/O, testable avec des fixtures)
# --------------------------------------------------------------------------


def analyser(
    meta: dict,
    areas: list[dict],
    devices: list[dict],
    entities: list[dict],
    states: list[dict],
    url: str = "",
    floors: list[dict] | None = None,
) -> dict:
    etats = {s["entity_id"]: s for s in states}
    pieces = {a["area_id"]: a.get("name") or a["area_id"] for a in areas}
    piece_etage = {a["area_id"]: a.get("floor_id") for a in areas}
    etages_meta = {}
    for f in floors or []:
        fid = f.get("floor_id")
        if fid:
            etages_meta[fid] = {
                "id": fid,
                "nom": f.get("name") or fid,
                "niveau": f.get("level"),
            }
    piece_appareil = {d["id"]: d.get("area_id") for d in devices}

    actives = [
        e
        for e in entities
        if not e.get("disabled_by") and not e.get("hidden_by")
    ]

    def _norm(t: str) -> str:
        return "".join(
            c for c in unicodedata.normalize("NFKD", t.lower()) if not unicodedata.combining(c)
        )

    def piece_par_nom(nom: str) -> str | None:
        """Repli : le nom de l'entité contient le nom d'une pièce.

        Beaucoup d'intégrations ne renseignent ni area_id sur l'entité ni area
        sur l'appareil (« TEMP GARAGE »). Le plus long nom de pièce gagne, pour
        que « chambre amis » passe avant « chambre ».
        """
        n = _norm(nom)
        cands = [aid for aid, pnom in pieces.items() if _norm(pnom) in n]
        if not cands:
            return None
        cands.sort(key=lambda aid: len(pieces[aid]), reverse=True)
        return cands[0]

    def piece_de(e: dict) -> str | None:
        aire = e.get("area_id") or piece_appareil.get(e.get("device_id"))
        if aire:
            return aire
        for brut in (
            e.get("name"),
            e.get("original_name"),
            ((etats.get(e.get("entity_id")) or {}).get("attributes") or {}).get("friendly_name"),
        ):
            if brut:
                touche = piece_par_nom(brut)
                if touche:
                    return touche
        return None

    # --- inventaire par famille -------------------------------------------
    familles: dict[str, list[dict]] = defaultdict(list)
    groupes_exclus = 0
    systeme_exclus = 0
    cartes_robot_exclues = 0

    entites_par_appareil: dict[str, list[str]] = defaultdict(list)
    for e in actives:
        if e.get("device_id"):
            entites_par_appareil[e["device_id"]].append(e["entity_id"])
    appareils_vacuum = {
        e.get("device_id")
        for e in actives
        if e["entity_id"].startswith("vacuum.") and e.get("device_id")
    }
    par_id = {e["entity_id"]: e for e in actives}
    nom_appareil = {
        d["id"]: (d.get("name_by_user") or d.get("name") or d["id"]) for d in devices
    }

    for e in actives:
        eid = e["entity_id"]
        domaine = eid.split(".", 1)[0]
        etat = etats.get(eid)
        nom = nom_lisible(e, etat)
        attrs = (etat or {}).get("attributes") or {}
        dc = attrs.get("device_class")
        aire = piece_de(e)

        fiche = {
            "entity_id": eid,
            "nom": nom,
            "piece": pieces.get(aire) if aire else None,
            "piece_id": aire,
            "etat": (etat or {}).get("state"),
            "unite": attrs.get("unit_of_measurement"),
            "device_class": dc,
        }

        if domaine == "light":
            if est_groupe_lumiere(etat):
                groupes_exclus += 1
                continue
            familles["lampes"].append(fiche)
        elif domaine == "switch":
            if est_prise_ou_lampe(eid, nom):
                familles["prises"].append(fiche)
        elif domaine == "sensor":
            if dc == "temperature":
                if est_systeme(eid, nom):
                    systeme_exclus += 1
                    fiche["systeme"] = True
                familles["temperatures"].append(fiche)
            elif dc == "humidity":
                familles["humidite"].append(fiche)
            elif dc == "power":
                familles["puissance"].append(fiche)
            elif dc == "energy":
                familles["energie"].append(fiche)
            elif dc == "battery":
                familles["batteries"].append(fiche)
            elif dc is None and RE_TEMPO.search(eid):
                familles["tempo"].append(fiche)
            if RE_SOLAIRE.search(f"{eid} {nom}") and dc in ("power", "energy"):
                familles["solaire"].append(fiche)
            if RE_PRONOTE.search(eid):
                familles["pronote"].append(fiche)
        elif domaine in FAMILLES_SIMPLES:
            if domaine == "camera" and (
                e.get("device_id") in appareils_vacuum
                or RE_CARTE_ROBOT.search(f"{eid} {nom}")
            ):
                cartes_robot_exclues += 1
                continue
            familles[FAMILLES_SIMPLES[domaine]].append(fiche)
        elif domaine == "binary_sensor":
            if RE_CHARGE.search(f"{eid} {nom}"):
                familles["charges"].append(fiche)

    # Tempo : les capteurs de tarif sont parfois des sensors sans device_class.
    for e in actives:
        eid = e["entity_id"]
        if RE_TEMPO.search(eid) and not any(
            f["entity_id"] == eid for f in familles["tempo"]
        ):
            etat = etats.get(eid)
            familles["tempo"].append(
                {
                    "entity_id": eid,
                    "nom": nom_lisible(e, etat),
                    "piece": None,
                    "etat": (etat or {}).get("state"),
                    "unite": ((etat or {}).get("attributes") or {}).get(
                        "unit_of_measurement"
                    ),
                    "device_class": ((etat or {}).get("attributes") or {}).get(
                        "device_class"
                    ),
                }
            )

    # --- véhicules : un appareil qui porte à la fois une batterie et un état de
    # charge. Un simple capteur de batterie (sonde Zigbee) n'en fait pas un véhicule,
    # et un robot aspirateur est exclu même s'il a les deux.
    par_appareil: dict[str, dict[str, list[str]]] = defaultdict(
        lambda: {"batteries": [], "charges": [], "distances": []}
    )
    # autonomie : capteur de distance (km) du même appareil que la batterie
    for e in actives:
        attrs = ((etats.get(e["entity_id"]) or {}).get("attributes")) or {}
        if (
            attrs.get("device_class") == "distance"
            and attrs.get("unit_of_measurement") in ("km", "mi")
            and e.get("device_id")
        ):
            par_appareil[e["device_id"]]["distances"].append(e["entity_id"])
    for famille, cle in (("batteries", "batteries"), ("charges", "charges")):
        for f in familles[famille]:
            e = par_id.get(f["entity_id"])
            if not e or not e.get("device_id"):
                continue
            if e["device_id"] in appareils_vacuum:
                continue
            par_appareil[e["device_id"]][cle].append(f["entity_id"])

    # statut de charge : capteur d'état (« Scheduled Charging », « Charging »…)
    STATUTS_CHARGE = {
        "scheduled charging", "charging", "finished", "disconnected",
        "ready for charging", "not charging", "paused", "charging paused",
    }
    statuts_appareil: dict[str, list[str]] = defaultdict(list)
    for e in actives:
        eid = e["entity_id"]
        if not eid.startswith("sensor.") or not e.get("device_id"):
            continue
        st = str(((etats.get(eid) or {}).get("state")) or "").lower()
        if st in STATUTS_CHARGE:
            statuts_appareil[e["device_id"]].append(eid)

    familles["vehicules"] = [
        {
            "entity_id": dev,
            "nom": nom_appareil.get(dev, dev),
            "piece": pieces.get(piece_appareil.get(dev)) if piece_appareil.get(dev) else None,
            "etat": None,
            "unite": None,
            "device_class": None,
            "batteries": d["batteries"],
            "charges": d["charges"],
            "distances": d.get("distances") or [],
            "statuts": statuts_appareil.get(dev, []),
        }
        for dev, d in par_appareil.items()
        if d["batteries"] and d["charges"]
    ]

    # Repli par nom pour les intégrations qui n'exposent aucun appareil :
    # « sensor.vehicule_test_batterie » + « binary_sensor.vehicule_test_charge ».
    deja = set()
    for v in familles["vehicules"]:
        deja.update(v["batteries"])
        deja.update(v["charges"])
    par_prefixe: dict[str, dict[str, list[str]]] = defaultdict(
        lambda: {"batteries": [], "charges": []}
    )
    for famille in ("batteries", "charges"):
        for f in familles[famille]:
            eid = f["entity_id"]
            e = par_id.get(eid)
            if eid in deja or (e and e.get("device_id")):
                continue
            if e and e.get("device_id") in appareils_vacuum:
                continue
            par_prefixe[_prefixe_entite(eid)][famille].append(eid)
    for pref, d in par_prefixe.items():
        if d["batteries"] and d["charges"]:
            familles["vehicules"].append(
                {
                    "entity_id": f"nom:{pref}",
                    "nom": pref.replace("_", " ").capitalize(),
                    "piece": None,
                    "etat": None,
                    "unite": None,
                    "device_class": None,
                    "batteries": d["batteries"],
                    "charges": d["charges"],
                }
            )

    # --- batterie du robot aspirateur : capteur de batterie du même appareil ---
    batteries_appareil: dict[str, list[str]] = defaultdict(list)
    for f in familles["batteries"]:
        e = par_id.get(f["entity_id"])
        if e and e.get("device_id"):
            batteries_appareil[e["device_id"]].append(f["entity_id"])
    for a in familles["aspirateurs"]:
        e = par_id.get(a["entity_id"]) or {}
        a["batteries"] = batteries_appareil.get(e.get("device_id") or "", [])

    # --- rangement dans HA -------------------------------------------------
    avec_piece = sum(1 for e in actives if piece_de(e))
    lampes = familles["lampes"]
    lampes_rangees = sum(1 for f in lampes if f["piece"])
    temps_reels = [f for f in familles["temperatures"] if not f.get("systeme")]
    temps_rangees = sum(1 for f in temps_reels if f["piece"])

    par_piece = Counter()
    for e in actives:
        aire = piece_de(e)
        if aire:
            par_piece[aire] += 1

    # --- cartes possibles --------------------------------------------------
    def compte(famille: str) -> int:
        return len(familles.get(famille, []))

    calendriers_ecole = [
        f
        for f in familles["calendriers"]
        if RE_ECOLE.search(f"{f['entity_id']} {f['nom']}")
    ]

    def carte(cid, titre, statut, raison, entites=()):
        return {
            "id": cid,
            "titre": titre,
            "statut": statut,  # ok | partiel | non
            "raison": raison,
            "entites": list(entites)[:8],
        }

    cartes = [
        carte(
            "accueil",
            "Accueil",
            "ok" if (compte("meteo") or compte("tempo")) else "non",
            "Météo, heure et Tempo"
            if (compte("meteo") or compte("tempo"))
            else "Ni météo ni Tempo détectés",
            [f["entity_id"] for f in familles["meteo"] + familles["tempo"]][:3],
        ),
        carte(
            "maison",
            "La maison parle",
            "ok"
            if (familles["vehicules"] or compte("aspirateurs") or compte("calendriers"))
            else "non",
            f"{len(familles['vehicules'])} véhicule(s), {compte('aspirateurs')} robot(s), {compte('calendriers')} calendrier(s)",
            [f["entity_id"] for f in familles["aspirateurs"]][:2],
        ),
        carte(
            "plan",
            "Plan de la maison",
            "ok" if (pieces and (compte("lampes") or temps_reels)) else ("partiel" if (compte("lampes") or temps_reels) else "non"),
            f"{len(pieces)} pièce(s) déclarée(s), {compte('lampes')} lampe(s), {len(temps_reels)} thermomètre(s)",
            [f["entity_id"] for f in lampes[:4]],
        ),
        carte(
            "meteo",
            "Météo",
            "ok" if compte("meteo") else "non",
            f"{compte('meteo')} station(s) météo"
            if compte("meteo")
            else "Aucune station météo détectée",
            [f["entity_id"] for f in familles["meteo"]],
        ),
        carte(
            "energie",
            "Énergie · aujourd'hui",
            # La courbe horaire s'obtient en intégrant la puissance : un capteur de
            # puissance suffit (c'est ce que fait le panneau). Un capteur d'énergie
            # seul ne donne ni l'instantané ni le profil horaire → partiel.
            "ok"
            if compte("puissance")
            else ("partiel" if compte("energie") else "non"),
            f"{compte('puissance')} capteur(s) de puissance, {compte('energie')} d'énergie, {compte('solaire')} solaire",
            [f["entity_id"] for f in familles["puissance"][:3]],
        ),
        carte(
            "agenda",
            "Au programme",
            "ok" if compte("calendriers") else "non",
            f"{compte('calendriers')} calendrier(s)",
            [f["entity_id"] for f in familles["calendriers"]],
        ),
        carte(
            "ecole",
            "École - horaires",
            "ok"
            if calendriers_ecole
            else ("partiel" if compte("calendriers") else "non"),
            f"{len(calendriers_ecole)} calendrier(s) d'école détecté(s)"
            if calendriers_ecole
            else "Aucun calendrier scolaire détecté",
            [f["entity_id"] for f in calendriers_ecole],
        ),
        carte(
            "devoirs",
            "Devoirs et moyennes",
            "ok" if compte("pronote") else "non",
            f"{compte('pronote')} capteur(s) Pronote"
            if compte("pronote")
            else "Aucun carnet de notes détecté",
            [f["entity_id"] for f in familles["pronote"][:4]],
        ),
        carte(
            "cameras",
            "Caméras",
            "ok" if compte("cameras") else "non",
            f"{compte('cameras')} caméra(s)"
            if compte("cameras")
            else "Aucune caméra détectée",
            [f["entity_id"] for f in familles["cameras"]],
        ),
        carte(
            "vehicule",
            "Véhicule (charge, batterie, autonomie)",
            "ok"
            if familles["vehicules"]
            else ("partiel" if compte("batteries") and compte("charges") else "non"),
            (
                "véhicule identifié : "
                + ", ".join(v["nom"] for v in familles["vehicules"])
            )
            if familles["vehicules"]
            else f"{compte('batteries')} capteur(s) de batterie, {compte('charges')} indicateur(s) de charge - aucun appareil ne porte les deux",
            [v["entity_id"] for v in familles["vehicules"]],
        ),
        carte(
            "tempo",
            "Tempo (couleur du jour, tarifs)",
            "ok"
            if any(RE_TEMPO_COULEUR.search(f["entity_id"]) for f in familles["tempo"])
            else ("partiel" if compte("tempo") else "non"),
            f"{compte('tempo')} entité(s) Tempo"
            + (
                " (couleur du jour détectée)"
                if any(RE_TEMPO_COULEUR.search(f["entity_id"]) for f in familles["tempo"])
                else " - pas de capteur de couleur identifiable"
            ),
            [f["entity_id"] for f in familles["tempo"][:4]],
        ),
        carte(
            "lampes",
            "Lampes (pastilles cliquables)",
            "ok" if compte("lampes") else "non",
            f"{compte('lampes')} lampe(s) individuelle(s)",
            [f["entity_id"] for f in lampes[:4]],
        ),
        carte(
            "prises",
            "Prises pilotables",
            "ok" if compte("prises") else "non",
            f"{compte('prises')} prise(s) / interrupteur(s)",
            [f["entity_id"] for f in familles["prises"][:4]],
        ),
    ]

    return {
        "outil": {"nom": "jwdb-decouvrir", "version": VERSION, "url": url},
        "home_assistant": {
            "version": meta.get("version"),
            "nom": meta.get("location_name"),
            "fuseau": meta.get("time_zone"),
            "unite": (meta.get("unit_system") or {}).get("temperature"),
            "pays": meta.get("country"),
        },
        "compteurs": {
            "entites_actives": len(actives),
            "entites_totales": len(entities),
            "appareils": len(devices),
            "pieces": len(pieces),
            "etats": len(states),
            "groupes_lampes_exclus": groupes_exclus,
            "sondes_systeme": systeme_exclus,
            "cartes_robot_exclues": cartes_robot_exclues,
        },
        "rangement": {
            "entites_avec_piece": avec_piece,
            "part_avec_piece": round(100 * avec_piece / len(actives), 1) if actives else 0.0,
            "lampes_avec_piece": lampes_rangees,
            "lampes_total": len(lampes),
            "temperatures_avec_piece": temps_rangees,
            "temperatures_total": len(temps_reels),
        },
        "pieces": [
            {
                "id": aid,
                "nom": nom,
                "floor_id": piece_etage.get(aid),
                "etage": (etages_meta.get(piece_etage.get(aid)) or {}).get("nom"),
                "entites": par_piece.get(aid, 0),
                "lampes": sum(1 for f in lampes if f["piece"] == nom),
                "temperatures": sum(1 for f in temps_reels if f["piece"] == nom),
            }
            for aid, nom in sorted(pieces.items(), key=lambda kv: kv[1].lower())
        ],
        "etages": [
            {
                "id": fid,
                "nom": info["nom"],
                "niveau": info["niveau"],
                "pieces": [
                    {"id": aid, "nom": pieces[aid]}
                    for aid in sorted(pieces, key=lambda x: pieces[x].lower())
                    if piece_etage.get(aid) == fid
                ],
            }
            for fid, info in sorted(
                etages_meta.items(),
                key=lambda kv: (
                    kv[1].get("niveau") is None,
                    kv[1].get("niveau") if kv[1].get("niveau") is not None else 0,
                    kv[1]["nom"].lower(),
                ),
            )
            if any(piece_etage.get(aid) == fid for aid in pieces)
        ],
        "familles": {k: v for k, v in sorted(familles.items())},
        "cartes": cartes,
    }


# --------------------------------------------------------------------------
# Accès Home Assistant (lecture seule)
# --------------------------------------------------------------------------


class ErreurHA(RuntimeError):
    pass


def _ws_url(url: str) -> str:
    u = url.rstrip("/")
    if u.startswith("https://"):
        return "wss://" + u[len("https://"):] + "/api/websocket"
    if u.startswith("http://"):
        return "ws://" + u[len("http://"):] + "/api/websocket"
    return "ws://" + u + "/api/websocket"


async def _appel(ws, message: dict, mid: int, timeout: float = 25.0) -> Any:
    await ws.send(json.dumps({**message, "id": mid}))
    while True:
        brut = await asyncio.wait_for(ws.recv(), timeout=timeout)
        data = json.loads(brut)
        if data.get("id") != mid:
            continue
        if not data.get("success"):
            err = data.get("error") or {}
            raise ErreurHA(f"{message['type']} : {err.get('message') or err}")
        return data.get("result")


async def interroger(url: str, token: str) -> dict:
    """Ouvre une connexion, lit les registres, referme. Aucune écriture."""
    try:
        async with websockets.connect(
            _ws_url(url), max_size=2**24, open_timeout=10
        ) as ws:
            hello = json.loads(await asyncio.wait_for(ws.recv(), timeout=10))
            if hello.get("type") != "auth_required":
                raise ErreurHA(f"réponse inattendue à la connexion : {hello.get('type')}")
            await ws.send(json.dumps({"type": "auth", "access_token": token}))
            rep = json.loads(await asyncio.wait_for(ws.recv(), timeout=10))
            if rep.get("type") == "auth_invalid":
                raise ErreurHA(
                    "jeton refusé (auth_invalid). Vérifier le jeton de longue durée."
                )
            if rep.get("type") != "auth_ok":
                raise ErreurHA(f"authentification : {rep.get('type')}")

            meta = await _appel(ws, {"type": "get_config"}, 1)
            areas = await _appel(ws, {"type": "config/area_registry/list"}, 2)
            entities = await _appel(ws, {"type": "config/entity_registry/list"}, 3)
            devices = await _appel(ws, {"type": "config/device_registry/list"}, 4)
            states = await _appel(ws, {"type": "get_states"}, 5)
            try:
                floors = await _appel(ws, {"type": "config/floor_registry/list"}, 6)
            except ErreurHA:
                # Home Assistant ancien : pas de registre d'étages.
                floors = []
    except (OSError, asyncio.TimeoutError) as exc:
        raise ErreurHA(f"connexion impossible à {url} : {exc}") from exc
    except websockets.InvalidStatus as exc:  # pragma: no cover
        raise ErreurHA(f"HTTP refusé par {url} : {exc}") from exc

    return {
        "meta": meta or {},
        "areas": areas or [],
        "devices": devices or [],
        "entities": entities or [],
        "states": states or [],
        "floors": floors or [],
    }


# --------------------------------------------------------------------------
# Restitution
# --------------------------------------------------------------------------


def _barre(titre: str) -> str:
    return f"\n{titre}\n" + "─" * len(titre)


def rapport_texte(r: dict) -> str:
    ha = r["home_assistant"]
    c = r["compteurs"]
    g = r["rangement"]
    lignes: list[str] = []

    lignes.append(
        f"Découverte Home Assistant - {r['outil']['url'] or '(url non précisée)'}"
    )
    lignes.append(
        f"HA {ha.get('version') or '?'} · « {ha.get('nom') or '?'} » · "
        f"{ha.get('fuseau') or '?'} · {ha.get('unite') or '?'}"
    )

    lignes.append(_barre("Inventaire"))
    lignes.append(
        f"  entités actives   {c['entites_actives']} / {c['entites_totales']}"
        f"   · appareils {c['appareils']}   · pièces {c['pieces']}"
    )
    lignes.append(
        f"  groupes de lampes exclus {c['groupes_lampes_exclus']}"
        f"   · sondes système {c['sondes_systeme']}"
        f"   · cartes de robot exclues {c.get('cartes_robot_exclues', 0)}"
    )

    lignes.append(_barre("Rangement dans Home Assistant"))
    lignes.append(
        f"  entités avec une pièce     {g['entites_avec_piece']} ({g['part_avec_piece']} %)"
    )
    lignes.append(
        f"  lampes avec une pièce      {g['lampes_avec_piece']} / {g['lampes_total']}"
    )
    lignes.append(
        f"  thermomètres avec pièce    {g['temperatures_avec_piece']} / {g['temperatures_total']}"
    )
    if g["lampes_total"]:
        part = g["lampes_avec_piece"] / g["lampes_total"]
        if part >= 0.8:
            verdict = "les pièces se déduisent presque seules"
        elif part >= 0.4:
            verdict = "l'assistant devra confirmer la moitié des pièces"
        else:
            verdict = "pré-remplissage faible : l'assistant devra demander les pièces"
        lignes.append(f"  → {verdict}")

    if r["pieces"]:
        lignes.append(_barre("Pièces"))
        for p in r["pieces"]:
            lignes.append(
                f"  {p['nom'][:24]:<24} {p['entites']:>4} entités"
                f"   {p['lampes']:>2} lampe(s)   {p['temperatures']:>2} thermomètre(s)"
            )

    lignes.append(_barre("Familles détectées"))
    for famille, items in r["familles"].items():
        if not items:
            continue
        apercu = ", ".join(
            (f["nom"] or f["entity_id"])[:28] for f in items[:3]
        )
        suite = f" +{len(items) - 3}" if len(items) > 3 else ""
        lignes.append(f"  {famille:<14} {len(items):>3}   {apercu}{suite}")

    lignes.append(_barre("Cartes possibles"))
    symbole = {"ok": "[OK]     ", "partiel": "[PARTIEL]", "non": "[NON]    "}
    for carte in r["cartes"]:
        lignes.append(f"  {symbole[carte['statut']]} {carte['titre']}")
        lignes.append(f"             {carte['raison']}")

    ok = sum(1 for x in r["cartes"] if x["statut"] == "ok")
    part = sum(1 for x in r["cartes"] if x["statut"] == "partiel")
    lignes.append(
        f"\n  Bilan : {ok} carte(s) prête(s), {part} partielle(s), "
        f"{len(r['cartes']) - ok - part} impossible(s)."
    )
    return "\n".join(lignes)


def _token(args) -> str:
    if args.token_env and os.environ.get(args.token_env):
        return os.environ[args.token_env].strip()
    chemin = pathlib.Path(args.token_file).expanduser()
    if chemin.exists():
        t = chemin.read_text().strip()
        if t:
            return t
    sys.exit(
        "Aucun jeton trouvé.\n"
        "  → HA : Profil → Sécurité → Jetons d'accès longue durée → Créer un jeton.\n"
        f"  → puis l'écrire dans {chemin} (chmod 600) ou l'exporter dans HA_TOKEN."
    )


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(
        description="Découverte d'un Home Assistant (lecture seule) et cartes possibles."
    )
    p.add_argument(
        "--url",
        default=os.environ.get("HA_URL", ""),
        help="URL de Home Assistant (défaut : $HA_URL)",
    )
    p.add_argument(
        "--token-file",
        default="~/ha.token",
        help="fichier contenant le jeton de longue durée (défaut : ~/ha.token)",
    )
    p.add_argument(
        "--token-env",
        default="HA_TOKEN",
        help="variable d'environnement du jeton (prioritaire sur le fichier)",
    )
    p.add_argument("--json", action="store_true", help="sortie JSON uniquement")
    p.add_argument("--out", help="écrire aussi le JSON dans ce fichier")
    p.add_argument("--version", action="version", version=f"jwdb-decouvrir {VERSION}")
    args = p.parse_args(argv)

    if not args.url:
        sys.exit("URL manquante : --url http://ip:8123 ou export HA_URL=...")

    token = _token(args)
    try:
        brut = asyncio.run(interroger(args.url, token))
    except ErreurHA as exc:
        print(f"Erreur : {exc}", file=sys.stderr)
        return 2

    resultat = analyser(
        brut["meta"],
        brut["areas"],
        brut["devices"],
        brut["entities"],
        brut["states"],
        url=args.url,
        floors=brut.get("floors"),
    )

    if args.out:
        pathlib.Path(args.out).write_text(
            json.dumps(resultat, ensure_ascii=False, indent=2), encoding="utf-8"
        )

    if args.json:
        print(json.dumps(resultat, ensure_ascii=False, indent=2))
    else:
        print(rapport_texte(resultat))
        if args.out:
            print(f"\nJSON écrit dans {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
