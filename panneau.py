#!/usr/bin/env python3
"""JWDB - Dashboard pour Home Assistant.

Panneau Home Assistant distribuable : profil d'une maison, cartes cochables,
page Énergie, Agenda, Caméras, réglages à la souris.

    python3 panneau.py --url http://192.168.1.10:8123 --token-file ~/ha.token

Le profil vit dans profil.json à côté de ce fichier (ou /data en Docker).
Le jeton n'est jamais renvoyé au navigateur.
"""

from __future__ import annotations

import argparse
import asyncio
import base64
import hashlib
import ipaddress
import json
import os
import pathlib
import queue
import re
import secrets
import shutil
import subprocess
import tarfile
import threading
import time
import unicodedata
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from zoneinfo import ZoneInfo

import websockets

import acces
import decouvrir
import profil as mod_profil

VERSION = "1.0.8-beta"
DEMARRE = time.time()

RACINE = pathlib.Path(__file__).resolve().parent
PAGE = RACINE / "web" / "panneau.html"
BIENVENUE = RACINE / "web" / "bienvenue.html"
CONNEXION = RACINE / "web" / "connexion.html"
FAVICON = RACINE / "web" / "favicon.svg"
MANIFESTE = RACINE / "web" / "manifest.webmanifest"
PROFIL_CHEMIN = RACINE / "profil.json"
CONFIG_CHEMIN = RACINE / "config.json"
FOND_CHEMIN = RACINE / "fond.jpg"

ETAT: dict = {"brut": None, "decouverte": None, "donnees": None, "maj": 0, "erreur": None}
VERROU = threading.Lock()
ABONNES: list[queue.Queue] = []
MAX_ABONNES = 32                     # flux SSE simultanés (écrans ouverts)
MAX_CONNEXIONS = 64                  # connexions HTTP traitées en même temps
HA_CFG = {"url": "", "token": ""}
SESSION: dict = {"thread": None, "stop": threading.Event(), "ws": None, "loop": None}
PRET: dict = {"ok": False}   # une configuration existe (assistant passé ou --sans-reseau)
SECRET = secrets.token_hex(32)
CODE_HASH = ""               # empreinte du code d'accès (config.json ou PANNEAU_CODE)
TOKEN_CHEMIN: pathlib.Path | None = None   # fichier jeton du service, si fourni
TENTATIVES: dict[str, list[float]] = {}
BLOCAGES: dict[str, float] = {}     # adresse → fin du blocage (epoch)


def lire_config(chemin) -> dict:
    """Lit la configuration (URL + jeton). Un fichier absent ou cassé = {}."""
    f = pathlib.Path(chemin)
    try:
        return json.loads(f.read_text(encoding="utf-8"))
    except Exception:
        return {}


def ecrire_config(chemin, url: str, token: str, code_hash: str | None = None,
                  fuseau: str | None = None) -> None:
    """Écrit la configuration en 600, de façon atomique : le jeton n'est jamais public.

    `code_hash=None` garde le code existant ; `code_hash=""` le supprime.
    """
    f = pathlib.Path(chemin)
    f.parent.mkdir(parents=True, exist_ok=True)
    corps = dict(lire_config(f))
    corps["url"] = url
    corps["token"] = token
    if code_hash is not None:
        if code_hash:
            corps["code"] = code_hash
        else:
            corps.pop("code", None)
    if fuseau:
        corps["fuseau"] = fuseau
    tmp = f.with_suffix(".tmp")
    tmp.write_text(json.dumps(corps, indent=2), encoding="utf-8")
    os.chmod(tmp, 0o600)
    os.replace(tmp, f)


def ecrire_token(chemin, token: str) -> None:
    """Met à jour le fichier jeton utilisé au démarrage (600, atomique).

    Sans cela, un jeton changé dans l'assistant était écrit dans config.json
    mais le fichier `~/ha.token` du service reprenait la main au redémarrage.
    """
    f = pathlib.Path(chemin)
    tmp = f.with_name(f.name + ".tmp")
    tmp.write_text(token.strip() + "\n", encoding="utf-8")
    os.chmod(tmp, 0o600)
    os.replace(tmp, f)


def secret_sessions(chemin) -> str:
    """Secret des cookies, conservé dans `config.json`.

    Tiré au hasard à chaque démarrage, il invalidait toutes les sessions : il
    fallait ressaisir le code après chaque redémarrage (mise à jour, reboot du
    conteneur). Il est désormais écrit une fois, en 600, à côté du jeton.
    """
    f = pathlib.Path(chemin)
    corps = lire_config(f)
    secret = corps.get("secret")
    if isinstance(secret, str) and len(secret) >= 32:
        return secret
    secret = secrets.token_hex(32)
    corps["secret"] = secret
    try:
        f.parent.mkdir(parents=True, exist_ok=True)
        tmp = f.with_suffix(".tmp")
        tmp.write_text(json.dumps(corps, indent=2), encoding="utf-8")
        os.chmod(tmp, 0o600)
        os.replace(tmp, f)
    except OSError as exc:
        print(
            f"[jwdb] secret non enregistré ({exc}) : le code sera redemandé au redémarrage",
            flush=True,
        )
    return secret


def url_valide(u: str) -> bool:
    return bool(re.match(r"^https?://[^\s/]+(:\d+)?(/.*)?$", u.strip()))


def _ouvrir(req: urllib.request.Request, timeout: float = 10):
    """Ouvre une requête dont l'adresse est construite par le panneau.

    `urlopen` accepte aussi `file://` et `ftp://` : une adresse de Home Assistant
    saisie avec un autre schéma ferait lire un fichier local au serveur. Le
    schéma est donc contrôlé ici, une fois pour tous les appels.
    """
    schema = urllib.parse.urlsplit(req.full_url).scheme.lower()
    if schema not in ("http", "https"):
        raise ValueError(f"schéma d'adresse refusé : {schema or 'aucun'}")
    return urllib.request.urlopen(req, timeout=timeout)  # nosec B310


def _hote_interdit(url: str) -> bool:
    """Refuse les adresses de métadonnées cloud (SSRF via /api/configurer).

    Le panneau est fait pour un Home Assistant du réseau local ; il n'a aucune
    raison d'aller lire 169.254.169.254 ou metadata.google.internal.
    """
    try:
        h = (urllib.parse.urlsplit((url or "").strip()).hostname or "").lower().rstrip(".")
    except ValueError:
        return True
    return h in ("169.254.169.254", "metadata.google.internal") or h.startswith("169.254.")


def _origine(url: str) -> tuple[str, str, int | None]:
    """(schéma, hôte, port) d'une URL, pour comparer deux adresses HA."""
    try:
        u = urllib.parse.urlsplit((url or "").strip())
        port = u.port
    except ValueError:
        return ("", "", None)
    if port is None and u.scheme in ("http", "https"):
        port = 443 if u.scheme == "https" else 80
    return (u.scheme.lower(), (u.hostname or "").lower(), port)


def _meme_origine(a: str, b: str) -> bool:
    return bool(a and b) and _origine(a) == _origine(b)


def demarrer_session(url: str, token: str, intervalle: int = 15) -> None:
    """Démarre la boucle HA (au boot ou après l'assistant)."""
    with VERROU:
        if SESSION["thread"] is not None and SESSION["thread"].is_alive():
            return
        SESSION["stop"].clear()
        t = threading.Thread(target=lambda: asyncio.run(_session(url, token)), daemon=True)
        t.start()
        SESSION["thread"] = t


def arreter_session() -> None:
    """Arrête proprement la boucle HA avant une reconfiguration."""
    SESSION["stop"].set()
    ws, loop = SESSION.get("ws"), SESSION.get("loop")
    if ws is not None and loop is not None:
        try:
            loop.call_soon_threadsafe(lambda: asyncio.ensure_future(ws.close()))
        except Exception:
            pass
    t = SESSION.get("thread")
    if t is not None:
        t.join(timeout=5)
    SESSION["thread"] = None
    SESSION["ws"] = None
    SESSION["loop"] = None

METEOS = {
    "clear-night": "le ciel est clair",
    "cloudy": "le temps est couvert",
    "fog": "il y a du brouillard",
    "hail": "il grêle",
    "lightning": "des orages sont présents",
    "lightning-rainy": "des orages et de la pluie",
    "partlycloudy": "le ciel est partiellement nuageux",
    "pouring": "il tombe des cordes",
    "rainy": "il pleut actuellement",
    "snowy": "il neige",
    "snowy-rainy": "neige et pluie mêlées",
    "sunny": "il fait un grand soleil",
    "windy": "il y a beaucoup de vent",
    "windy-variant": "il y a du vent",
    "exceptional": "temps exceptionnel",
}


def fr(v, dec: int = 1) -> str:
    try:
        n = float(v)
    except (TypeError, ValueError):
        return "-"
    if dec == 0:
        return f"{round(n):,}".replace(",", " ")
    return f"{n:.{dec}f}".replace(".", ",")


def _nombre(valeur):
    """Nombre exploitable ou None (les entités HA renvoient des chaînes)."""
    try:
        return float(valeur)
    except (TypeError, ValueError):
        return None


def _heure(valeur) -> str:
    """« 22:00:00 » -> « 22:00 » ; vide si l'entité n'a pas d'horaire lisible."""
    texte = str(valeur or "").strip()
    if len(texte) >= 5 and texte[2] == ":":
        return texte[:5]
    return ""


def _etats(brut: dict) -> dict:
    return {s["entity_id"]: s for s in (brut.get("states") or [])}


def _val(etats: dict, eid: str):
    s = etats.get(eid)
    return None if not s else s.get("state")


def _attrs(etats: dict, eid: str) -> dict:
    s = etats.get(eid)
    return (s or {}).get("attributes") or {}


ETATS_FR = {
    "on": "allumé",
    "off": "éteint",
    "unavailable": "indisponible",
    "unknown": "inconnu",
    "home": "présent",
    "not_home": "absent",
    "playing": "en lecture",
    "paused": "en pause",
    "idle": "au repos",
    "standby": "veille",
    "heat": "chauffage",
    "cool": "climatisation",
    "auto": "automatique",
    "dry": "déshumidification",
    "fan_only": "ventilation",
    "heat_cool": "chaud/froid",
    "docked": "au repos",
    "cleaning": "nettoie",
    "returning": "rentre à sa base",
    "washing": "lave la serpillière",
    "emptying": "vide son bac",
    "error": "en erreur",
    "charging": "en charge",
    "charging_completed": "a fini et rechargé",
    "sleeping": "au repos",
    "locked": "verrouillé",
    "unlocked": "déverrouillé",
    "open": "ouvert",
    "closed": "fermé",
    "recording": "enregistre",
    "streaming": "en direct",
    "offline": "hors ligne",
    "scheduled charging": "charge programmée",
    "finished": "terminée",
    "disconnected": "débranchée",
    "ready for charging": "prête à charger",
    "not charging": "ne charge pas",
}


def etat_fr(etat, domaine: str = "") -> str:
    """Traduit un état Home Assistant en français lisible.

    Les états bruts (« on », « playing », « not_home ») n'ont pas leur place sur
    un panneau familial.
    """
    if etat is None:
        return "-"
    brut = str(etat).strip()
    if not brut:
        return "-"
    cle = brut.lower()
    if domaine == "light":
        if cle == "on":
            return "allumée"
        if cle == "off":
            return "éteinte"
    if domaine == "climate":
        if cle == "on":
            return "en marche"
        if cle == "off":
            return "arrêté"
    return ETATS_FR.get(cle, brut.replace("_", " "))


def _choisir(famille: list[dict], *motifs: str, defaut: bool = False) -> dict | None:
    """Première entité dont l'id contient un motif. `defaut` : repli sur la première.

    Pour l'énergie, on ne veut PAS de repli : afficher la puissance d'une prise
    comme « consommation totale » serait faux sans le dire.
    """
    for m in motifs:
        for f in famille:
            if m in f["entity_id"]:
                return f
    return famille[0] if (defaut and famille) else None


def _iso(x) -> str:
    """Un horodatage de calendrier arrive en {'dateTime': ...} ou {'date': ...}."""
    if isinstance(x, dict):
        return x.get("dateTime") or x.get("date") or ""
    return x or ""


def _titre_evenement(cal: dict, titre: str) -> str:
    """Titre lisible : les événements Tempo sont des emojis seuls."""
    brut = (titre or "").strip()
    nom = f"{cal.get('nom', '')} {cal.get('entity_id', '')}".lower()
    if "tempo" not in nom:
        return titre
    couleurs = {"⚪": "blanc", "🔵": "bleu", "🔴": "rouge"}
    propre = brut.replace("\ufe0f", "").strip()
    if propre in couleurs:
        return f"Tempo {couleurs[propre]}"
    if propre.lower() in couleurs.values():
        return f"Tempo {propre.lower()}"
    return titre


def _evenement_passe(e: dict, maintenant: datetime | None = None) -> bool:
    """Vrai si l'événement est terminé (tâche passée).

    Une journée entière reste « en cours » jusqu'à la fin de sa date ; un
    événement horaire est passé dès que sa fin (ou son début sans fin) est
    dépassée.
    """
    debut = str(e.get("debut") or "")
    if not debut:
        return False
    maintenant = maintenant or datetime.now(FUSEAU)
    if len(debut) <= 10:
        return debut < maintenant.date().isoformat()
    fin = str(e.get("fin") or debut)
    try:
        moment = datetime.fromisoformat(fin.replace("Z", "+00:00"))
    except ValueError:
        return False
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=FUSEAU)
    return moment <= maintenant


def evenements(url: str, token: str, calendriers: list[dict], jours: int = 7,
               masquer: tuple[str, ...] = (),
               debut: datetime | None = None, fin: datetime | None = None,
               priorites: dict[str, int] | None = None) -> list[dict]:
    """Événements d'une plage (REST /api/calendars, lecture seule).

    `masquer` vient du profil : certains foyers ont des calendriers de service
    (« REPOS », « semaine 42 ») qui ne sont pas des rendez-vous.
    """
    if debut is None:
        debut = datetime.now(FUSEAU).replace(hour=0, minute=0, second=0, microsecond=0)
    if fin is None:
        fin = debut + timedelta(days=jours)
    q = urllib.parse.urlencode(
        {
            "start": debut.isoformat(),
            "end": fin.isoformat(),
        }
    )
    evts: list[dict] = []
    maintenant = datetime.now(FUSEAU)
    for rang, cal in enumerate(calendriers):
        u = f"{url.rstrip('/')}/api/calendars/{cal['entity_id']}?{q}"
        req = urllib.request.Request(u, headers={"Authorization": f"Bearer {token}"})
        try:
            with _ouvrir(req, timeout=5) as r:
                for e in json.loads(r.read().decode()):
                    titre = e.get("summary") or "-"
                    brut = titre.strip()
                    if any(
                        brut.upper() == m.upper() or brut.lower().startswith(m.lower())
                        for m in masquer
                    ):
                        continue  # calendrier de service, pas un rendez-vous
                    titre = _titre_evenement(cal, titre)
                    debut_ev = _iso(e.get("start"))
                    fin_ev = _iso(e.get("end"))
                    ev = {
                        "titre": titre,
                        "debut": debut_ev,
                        "fin": fin_ev,
                        "jour": debut_ev[:10],
                        "calendrier": cal["nom"],
                        "lieu": (e.get("location") or "").strip(),
                        "entite": cal["entity_id"],
                        "priorite": (priorites or {}).get(cal["entity_id"], rang),
                    }
                    ev["passe"] = _evenement_passe(ev, maintenant)
                    evts.append(ev)
        except Exception:
            continue
    # priorité = ordre des calendriers cochés, puis heure de début
    evts.sort(key=lambda e: (e.get("priorite", 99), e["debut"]))
    return evts


FUSEAU = ZoneInfo("Europe/Paris")


def definir_fuseau(nom: str | None) -> None:
    """Adopte le fuseau de Home Assistant (Europe/Paris au démarrage)."""
    global FUSEAU
    nom = (nom or "").strip()
    if not nom:
        return
    try:
        FUSEAU = ZoneInfo(nom)
    except Exception:
        pass


def _masques(profil: dict | None) -> tuple[str, ...]:
    """Titres d'événements à ignorer, réglés dans le profil."""
    agenda = (profil or {}).get("agenda") or {}
    liste = agenda.get("masquer") if isinstance(agenda, dict) else None
    if not isinstance(liste, list):
        return ()
    return tuple(x for x in liste if isinstance(x, str) and x)


JOURS_LONGS = ["Lun", "Mar", "Mer", "Jeu", "Ven", "Sam", "Dim"]
MOIS_FR = [
    "janvier", "février", "mars", "avril", "mai", "juin",
    "juillet", "août", "septembre", "octobre", "novembre", "décembre",
]
MOIS_COURTS = ["JAN", "FÉV", "MAR", "AVR", "MAI", "JUIN",
               "JUIL", "AOÛ", "SEP", "OCT", "NOV", "DÉC"]


def _libelle_semaine(debut: date) -> str:
    """« Semaine 50 - du 7 au 13 décembre » (ou à cheval sur deux mois)."""
    fin = debut + timedelta(days=6)
    num = debut.isocalendar().week
    if debut.month == fin.month:
        return f"Semaine {num} - du {debut.day} au {fin.day} {MOIS_FR[fin.month - 1]}"
    return (
        f"Semaine {num} - du {debut.day} {MOIS_FR[debut.month - 1]} "
        f"au {fin.day} {MOIS_FR[fin.month - 1]}"
    )


def couleur_tempo(titre: str) -> str:
    """Couleur Tempo d'un événement de calendrier (« Jour rouge » → rouge)."""
    t = (titre or "").lower()
    for couleur in ("rouge", "blanc", "bleu"):
        if couleur in t:
            return couleur
    return ""


def tempo_jours(url: str, token: str, dec: dict, actif: bool,
                debut: datetime, fin: datetime) -> dict:
    """Couleur Tempo de chaque jour, quand l'indicateur est demandé pour la vue."""
    if not actif:
        return {}
    cal = next(
        (
            c
            for c in (dec.get("familles") or {}).get("calendriers", [])
            if "tempo" in str(c.get("entity_id") or "").lower()
        ),
        None,
    )
    if not cal:
        return {}
    try:
        evts = evenements(url, token, [cal], debut=debut, fin=fin)
    except Exception:  # noqa: BLE001 - Tempo absent : l'agenda reste utilisable
        return {}
    out: dict = {}
    for e in evts:
        couleur = couleur_tempo(e.get("titre", ""))
        if couleur:
            out[e["jour"]] = couleur
    return out


def jours_liste(evts: list[dict], nb: int, principal: str,
                tempo: dict | None = None) -> list[dict]:
    """Jours à venir sous la forme de la carte Calendrier (pastille + événements)."""
    aujourd = datetime.now(FUSEAU).date()
    tempo = tempo or {}
    par_jour: dict = {}
    for e in evts:
        par_jour.setdefault(e.get("jour"), []).append(e)
    out = []
    for i in range(nb):
        d = aujourd + timedelta(days=i)
        iso = d.isoformat()
        evs = sorted(
            par_jour.get(iso, []),
            key=lambda e: (e.get("priorite", 99), e.get("debut", "")),
        )
        if not evs and d != aujourd:
            continue
        out.append(
            {
                "jour": iso,
                "jour_court": JOURS_LONGS[d.weekday()],
                "num": d.day,
                "mois_court": MOIS_COURTS[d.month - 1],
                "aujourdhui": d == aujourd,
                "tempo": tempo.get(iso, ""),
                "evenements": [
                    {
                        "titre": e["titre"],
                        "heure": e["debut"][11:16] if len(e["debut"]) > 10 else "",
                        "fin": e["fin"][11:16] if len(e["fin"]) > 10 else "",
                        "calendrier": e.get("calendrier", ""),
                        "calendrier_id": e.get("entite", ""),
                        "lieu": e.get("lieu", ""),
                        "principal": e.get("entite") == principal,
                        "journee": len(e["debut"]) <= 10,
                        "passe": bool(e.get("passe")),
                        "priorite": e.get("priorite", 99),
                    }
                    for e in evs
                ],
            }
        )
    return out


def _calendrier_principal(profil: dict | None) -> str:
    """Calendrier dont les événements passent au premier plan (les horaires de travail)."""
    agenda = (profil or {}).get("agenda") or {}
    if isinstance(agenda, dict):
        choisi = agenda.get("calendrier_principal")
        if isinstance(choisi, str) and choisi:
            return choisi
    return ""


def _bornes_vue(vue: str, ref: date) -> tuple[date, date]:
    """Première et dernière date de la vue (jour, semaine, mois, année, liste)."""
    if vue == "jour":
        return ref, ref
    if vue == "liste":
        # la liste commence aujourd'hui : les jours passés ne servent à rien
        return ref, ref + timedelta(days=20)
    if vue == "mois":
        d0 = ref.replace(day=1)
        d1 = (d0 + timedelta(days=32)).replace(day=1) - timedelta(days=1)
        return d0, d1
    if vue == "annee":
        return date(ref.year, 1, 1), date(ref.year, 12, 31)
    d0 = ref - timedelta(days=ref.weekday())
    return d0, d0 + timedelta(days=6)


def _epoch(iso: str) -> float:
    return datetime.fromisoformat(iso.replace("Z", "+00:00")).timestamp()


def _serie_puissance(url: str, token: str, eid: str, debut: datetime) -> list[tuple[float, float]]:
    """Points (epoch, watts) d'un capteur de puissance depuis `debut`."""
    q = urllib.parse.urlencode(
        {"filter_entity_id": eid, "minimal_response": "", "no_attributes": ""}
    )
    u = f"{url.rstrip('/')}/api/history/period/{urllib.parse.quote(debut.isoformat())}?{q}"
    req = urllib.request.Request(u, headers={"Authorization": f"Bearer {token}"})
    with _ouvrir(req, timeout=12) as r:
        data = json.loads(r.read().decode())
    if not data:
        return []
    pts: list[tuple[float, float]] = []
    for s in data[0]:
        try:
            pts.append((_epoch(s["last_changed"]), float(s["state"])))
        except (KeyError, ValueError):
            continue
    return pts


def _kwh_par_tranche(pts, debut: datetime, heures: int = 24, largeur: int = 2) -> list[float]:
    """Intègre la puissance en kWh par tranche de `largeur` heures (trapèzes)."""
    n = heures // largeur
    out = [0.0] * n
    base = debut.timestamp()
    for (t0, v0), (t1, v1) in zip(pts, pts[1:]):
        dt = t1 - t0
        if dt <= 0 or dt > 6 * 3600:
            continue  # trou de mesure : ne pas extrapoler
        for i in range(n):
            a = base + i * largeur * 3600
            b = a + largeur * 3600
            lo, hi = max(t0, a), min(t1, b)
            if hi <= lo:
                continue
            v = v0 + (v1 - v0) * (((lo + hi) / 2) - t0) / dt
            out[i] += v * (hi - lo) / 3600 / 1000
    return out


ENERGIE_CACHE: dict = {
    "ts": 0.0, "barres": [0.0] * 24, "auto": [0.0] * 24, "injecte": [0.0] * 24,
}


def jours_agenda(evts: list[dict], n: int = 3, limite: int | None = 3) -> list[dict]:
    """Les prochains jours, avec les rendez-vous du jour.

    `limite` borne le nombre d'événements par jour (3 par défaut) ; `None`
    laisse tout passer, la carte se charge du défilement.
    Le premier rendez-vous horaire reste prioritaire ; un événement de journée
    entière (anniversaire, vacances, Tempo…) complète la ligne s'il reste de la
    place. « REPOS » n'apparaît que s'il n'y a rien d'autre.
    """
    aujourd = datetime.now(FUSEAU).date()
    out = []
    for i in range(n):
        d = aujourd + timedelta(days=i)
        cle = d.isoformat()
        du_jour = sorted(
            (e for e in evts if e.get("jour") == cle),
            key=lambda e: (e.get("priorite", 99), e.get("debut", "")),
        )
        horaires = [
            e
            for e in du_jour
            if len(e.get("debut", "")) > 10
            and "REPOS" not in (e.get("titre") or "").upper()
        ]
        journee = [
            e
            for e in du_jour
            if len(e.get("debut", "")) <= 10
            and "REPOS" not in (e.get("titre") or "").upper()
        ]
        if limite is None:
            choisis = list(horaires) + list(journee)
        else:
            choisis = horaires[:limite]
            if len(choisis) < limite:
                choisis += journee[: limite - len(choisis)]
        repo = None
        if not choisis:
            repo = next(
                (
                    e
                    for e in du_jour
                    if "REPOS" in (e.get("titre") or "").upper()
                ),
                None,
            )
        if i == 0:
            libelle = "aujourd'hui"
        elif i == 1:
            libelle = "demain"
        else:
            jours = ["lun.", "mar.", "mer.", "jeu.", "ven.", "sam.", "dim."]
            libelle = f"{jours[d.weekday()]} {d.day}"
        premier = choisis[0] if choisis else repo
        out.append(
            {
                "libelle": libelle,
                "titre": premier["titre"] if premier else "-",
                "debut": premier["debut"][11:16] if premier and len(premier.get("debut", "")) > 10 else "",
                "fin": premier["fin"][11:16] if premier and len(premier.get("fin", "")) > 10 else "",
                "repos": not choisis,
                "evenements": [
                    {
                        "titre": e.get("titre") or "-",
                        "debut": e.get("debut", ""),
                        "fin": e.get("fin", ""),
                        "calendrier": e.get("calendrier", ""),
                        "lieu": e.get("lieu", ""),
                        "passe": bool(e.get("passe")),
                        "priorite": e.get("priorite", 99),
                    }
                    for e in choisis
                ],
            }
        )
    return out


def _plage_jour(evts: list[dict], entite: str, jour: str) -> str | None:
    """Premier cours → dernier cours d'une journée, pour un calendrier donné."""
    es = [
        e
        for e in evts
        if e.get("entite") == entite and e.get("jour") == jour and len(e.get("debut", "")) > 10
    ]
    if not es:
        return None
    debut = min(e["debut"][11:16] for e in es)
    fins = [e["fin"][11:16] for e in es if len(e.get("fin", "")) > 10]
    fin = max(fins) if fins else ""
    return f"{debut} - {fin}" if fin else debut


RE_PRONOTE = re.compile(r"pronote", re.I)
# Ambre fixe : une couleur lisible au premier jet, indépendante de l'accent
# choisi (l'utilisateur la remplace ensuite dans les réglages).
COULEUR_ENFANT = "#ffb861"
MOTS_PARASITES = {
    "calendar", "calendrier", "pronote", "ecole", "école", "school",
    "emploi", "temps", "timetable", "homework", "devoirs", "du", "de", "des",
}


def _prenom_enfant(fiche: dict) -> str:
    """Prénom tiré du nom ou de l'identifiant d'un calendrier d'école.

    Pronote publie un calendrier par élève (`calendar.pronote_alice`) ou un nom
    lisible (« Pronote - Alice »). On retire les mots de service et les
    numéros, puis on garde au plus deux mots.
    """
    for source in (fiche.get("nom") or "", (fiche.get("entity_id") or "").split(".")[-1]):
        mots = [
            m for m in re.split(r"[\s_\-.]+", str(source))
            if m and not m.isdigit() and m.lower() not in MOTS_PARASITES
        ]
        if mots:
            return " ".join(m[:1].upper() + m[1:] for m in mots[:2])
    return ""


def enfants_depuis_pronote(dec: dict, profil: dict) -> dict:
    """Crée la liste des enfants quand Pronote est détecté et qu'elle est vide.

    Sans cela, « Horaires écoles » cochée n'affiche rien : `plages_enfants()`
    parcourt les enfants du profil. Les prénoms viennent des calendriers
    Pronote, avec la couleur ambre par défaut. Enregistré une fois, puis laissé
    tel quel : l'utilisateur peut renommer, recolorer ou retirer chaque enfant.
    """
    # `enfants_auto` : la déduction n'a lieu qu'une fois. Si l'utilisateur
    # retire ensuite tous les enfants, on ne les recrée pas dans son dos.
    if profil.get("enfants") or profil.get("enfants_auto"):
        return profil
    trouves: dict[str, str] = {}
    for f in (dec.get("familles") or {}).get("calendriers", []):
        if not RE_PRONOTE.search(f"{f.get('entity_id', '')} {f.get('nom', '')}"):
            continue
        prenom = _prenom_enfant(f)
        if prenom and prenom not in trouves:
            trouves[prenom] = f["entity_id"]
    if not trouves:
        return profil
    profil["enfants"] = trouves
    profil["enfants_auto"] = True
    carte = (profil.setdefault("cartes", {})
             .setdefault("agenda", {"actif": True, "options": {}}))
    options = carte.setdefault("options", {})
    couleurs = options.setdefault("enfants_couleurs", {})
    for prenom in trouves:
        couleurs.setdefault(prenom, COULEUR_ENFANT)
    try:
        mod_profil.enregistrer(PROFIL_CHEMIN, profil)
        print(f"[jwdb] enfants repérés dans Pronote : {', '.join(trouves)}", flush=True)
    except Exception as exc:                                  # noqa: BLE001
        print(f"[jwdb] enfants non enregistrés ({exc})", flush=True)
    return profil


TAILLE_CAMERA_AUTO = (4, 5)     # caméra posée seule sur la page Caméras


def _case_libre(cartes: list[dict], w: int, h: int) -> tuple[int, int] | None:
    """Première case (x, y) de la grille où loger une carte w × h."""
    g = mod_profil.GRILLE
    occupe = [[False] * g for _ in range(g)]
    for c in cartes:
        x0, y0 = int(c.get("x", 0)), int(c.get("y", 0))
        for y in range(max(0, y0), min(g, y0 + int(c.get("h", 1)))):
            for x in range(max(0, x0), min(g, x0 + int(c.get("w", 1)))):
                occupe[y][x] = True
    for y in range(g - h + 1):
        for x in range(g - w + 1):
            if not any(occupe[yy][xx] for yy in range(y, y + h) for xx in range(x, x + w)):
                return x, y
    return None


def page_cameras(profil: dict) -> str | None:
    """Identifiant de la page qui reçoit les caméras : `cameras`, sinon celle nommée Caméras."""
    pages = profil.get("pages")
    if not isinstance(pages, dict):
        return None
    if "cameras" in pages and "cameras" not in (profil.get("pages_supprimees") or []):
        return "cameras"
    for pid, nom in (profil.get("noms_pages") or {}).items():
        if pid in pages and isinstance(nom, str) and re.match(r"^cam[eé]ras?$", nom.strip(), re.I):
            return pid
    return None


def cameras_depuis_decouverte(dec: dict, profil: dict) -> dict:
    """Ajoute une carte `cam:<entité>` à la page Caméras pour chaque caméra vue.

    Une caméra ajoutée dans Home Assistant après l'installation arrive donc
    seule sur la page (celle d'identifiant `cameras`, ou à défaut une page
    nommée « Caméras »). Une caméra retirée à la main (× sur sa carte) est
    notée dans `cameras_ignorees` et n'est pas rajoutée ; la reprendre depuis
    « Ajouter une carte » la sort de cette liste. Une page Caméras supprimée
    n'est pas recréée.
    """
    pid = page_cameras(profil)
    if pid is None:
        return profil
    pages = profil["pages"]
    if not isinstance(pages.get(pid), list):
        return profil
    ignorees = {str(x) for x in (profil.get("cameras_ignorees") or []) if isinstance(x, str)}
    presentes = {
        str(c.get("id")).split("#", 1)[0]
        for liste in pages.values() if isinstance(liste, list)
        for c in liste if isinstance(c, dict) and str(c.get("id", "")).startswith("cam:")
    }
    ajoutes = []
    for cam in cameras_utiles(dec):
        eid = str(cam.get("entity_id") or "")
        if not eid or f"cam:{eid}" in presentes or eid in ignorees:
            continue
        w, h = TAILLE_CAMERA_AUTO
        place = _case_libre(pages[pid], w, h)
        if place is None:
            print("[jwdb] caméras : plus de place sur la page Caméras", flush=True)
            break
        pages[pid].append({"id": f"cam:{eid}", "x": place[0], "y": place[1], "w": w, "h": h})
        presentes.add(f"cam:{eid}")
        ajoutes.append(eid)
    if ajoutes:
        try:
            mod_profil.enregistrer(PROFIL_CHEMIN, profil)
            print(f"[jwdb] caméra(s) ajoutée(s) à la page Caméras : {', '.join(ajoutes)}", flush=True)
        except Exception as exc:                                  # noqa: BLE001
            print(f"[jwdb] caméras non enregistrées ({exc})", flush=True)
    return profil


def plages_enfants(profil: dict, evts: list[dict], jours: list[str]) -> dict:
    """Début → fin des cours de chaque enfant, jour par jour.

    Sert aux lignes « horaires d'école » des listes d'agenda : on résume le
    premier et le dernier cours, sans reprendre les événements Pronote (qui ont
    déjà leur propre ligne).
    """
    couleurs = (
        (((profil.get("cartes") or {}).get("agenda") or {}).get("options") or {})
        .get("enfants_couleurs")
        or {}
    )
    out: dict = {}
    for nom, entite in (profil.get("enfants") or {}).items():
        for jour in jours:
            es = [
                e
                for e in evts
                if e.get("entite") == entite
                and e.get("jour") == jour
                and len(e.get("debut", "")) > 10
            ]
            if not es:
                continue
            debut = min(e["debut"][11:16] for e in es)
            fins = [e["fin"][11:16] for e in es if len(e.get("fin", "")) > 10]
            out.setdefault(jour, []).append(
                {
                    "nom": nom,
                    "debut": debut,
                    "fin": max(fins) if fins else "",
                    "couleur": couleurs.get(nom, "") if isinstance(couleurs, dict) else "",
                }
            )
    return out


def lignes_horaires_ecole(plages: dict, aujourd: str, demain: str,
                          priorite: int = 99) -> list[dict]:
    """Lignes « Horaires d'école » de la carte Agenda.

    En semaine : une ligne par enfant avec les horaires du jour, et ceux de
    demain à droite. Le dimanche, l'école du jour n'existe pas : on affiche
    quand même une ligne « école demain » avec les horaires du lendemain.
    """
    lignes: list[dict] = []
    demain_par_nom = {pl["nom"]: pl for pl in plages.get(demain, [])}
    noms_aujourd: set[str] = set()
    for pl in plages.get(aujourd, []):
        noms_aujourd.add(pl["nom"])
        suite = demain_par_nom.get(pl["nom"])
        lignes.append(
            {
                "titre": pl["nom"],
                "heure": pl["debut"],
                "fin": pl["fin"],
                # les horaires de demain, à droite de ceux du jour
                "demain": f"{suite['debut']} - {suite['fin']}" if suite else "",
                "calendrier": "Horaires d'école",
                "principal": False,
                "journee": False,
                "couleur": pl["couleur"],
                "ecole": True,
                "ecole_demain": False,
                "priorite": priorite,
            }
        )
    if date.fromisoformat(aujourd).weekday() == 6:
        for pl in plages.get(demain, []):
            if pl["nom"] in noms_aujourd:
                continue
            lignes.append(
                {
                    "titre": pl["nom"],
                    "heure": pl["debut"],
                    "fin": pl["fin"],
                    "demain": "",
                    "calendrier": "Horaires d'école",
                    "principal": False,
                    "journee": False,
                    "couleur": pl["couleur"],
                    "ecole": True,
                    "ecole_demain": True,
                    "priorite": priorite,
                }
            )
    return lignes


def enfants_plages(profil: dict, evts: list[dict]) -> list[dict]:
    auj = datetime.now(FUSEAU).date()
    dem = auj + timedelta(days=1)
    return [
        {
            "nom": nom,
            "aujourdhui": _plage_jour(evts, entite, auj.isoformat()),
            "demain": _plage_jour(evts, entite, dem.isoformat()),
        }
        for nom, entite in (profil.get("enfants") or {}).items()
    ]


def rafraichir_energie(url: str, token: str, entite_conso: str,
                       entite_solaire: str = "") -> None:
    """Barres horaires de la carte Énergie : réseau, autoconsommé, injecté.

    Même répartition que la carte « Courbe 24 h » (repartir_energie) pour que
    les couleurs des deux graphiques parlent de la même chose. Sans capteur
    solaire, autoconsommé et injecté restent à zéro.
    """
    debut = datetime.now(FUSEAU).replace(hour=0, minute=0, second=0, microsecond=0)
    try:
        conso_h = _kwh_par_tranche(
            _serie_puissance(url, token, entite_conso, debut), debut, largeur=1
        )
    except Exception:
        conso_h = [0.0] * 24
    sol_h = [0.0] * 24
    if entite_solaire:
        try:
            sol_h = _kwh_par_tranche(
                _serie_puissance(url, token, entite_solaire, debut), debut, largeur=1
            )
        except Exception:
            sol_h = [0.0] * 24
    rep = repartir_energie(conso_h, sol_h)
    ENERGIE_CACHE.update(
        ts=time.time(),
        barres=[round(x, 2) for x in rep["importe"]],
        auto=[round(x, 2) for x in rep["auto"]],
        injecte=[round(x, 2) for x in rep["injecte"]],
    )


# ---- page Énergie : bilan complet d'une journée -----------------------------

ENERGIE_PAGES: dict = {}     # « AAAA-MM-JJ » -> {"ts": float, "data": dict}
ENERGIE_TTL = 60


def _etat_entite(url: str, token: str, eid: str):
    """État courant d'une entité (None si elle n'existe pas)."""
    if not eid:
        return None
    try:
        req = urllib.request.Request(
            f"{url.rstrip('/')}/api/states/{eid}", headers={"Authorization": f"Bearer {token}"}
        )
        with _ouvrir(req, timeout=8) as r:
            return json.loads(r.read().decode()).get("state")
    except Exception:
        return None


def _historique(url: str, token: str, eids: list[str], debut: datetime, fin: datetime) -> dict:
    """Séries d'états (lecture seule) pour plusieurs entités sur une plage."""
    if not eids:
        return {}
    q = urllib.parse.urlencode(
        {
            "filter_entity_id": ",".join(eids),
            "end_time": fin.isoformat(),
            "minimal_response": "",
            "no_attributes": "",
        }
    )
    u = f"{url.rstrip('/')}/api/history/period/{urllib.parse.quote(debut.isoformat())}?{q}"
    req = urllib.request.Request(u, headers={"Authorization": f"Bearer {token}"})
    with _ouvrir(req, timeout=25) as r:
        data = json.loads(r.read().decode())
    series: dict = {}
    for s in data if isinstance(data, list) else []:
        if s and isinstance(s[0], dict) and s[0].get("entity_id"):
            series[s[0]["entity_id"]] = s
    return series


def _kwh_horaires(serie: list[dict], debut: datetime, fin: datetime) -> list[float]:
    """kWh par heure (intégration trapèze) depuis une série d'états en watts."""
    points = []
    for s in serie or []:
        try:
            points.append((_epoch(s["last_changed"]), float(s["state"])))
        except (KeyError, TypeError, ValueError):
            continue
    heures = [0.0] * 24
    precedent = None
    for t, w in points:
        moment = datetime.fromtimestamp(t, FUSEAU)
        if not (debut <= moment < fin):
            precedent = None
            continue
        if precedent is not None:
            dt = (t - precedent[0]) / 3600.0
            if 0 < dt <= 2:        # trou de plus de 2 h : on n'extrapole pas
                heures[precedent[1].hour] += (precedent[2] + w) / 2.0 * dt / 1000.0
        precedent = (t, moment, w)
    return heures


def _par_id(famille: list[dict], eid: str | None) -> dict | None:
    """L'entité choisie par l'utilisateur, si elle existe encore dans la découverte."""
    if not eid:
        return None
    for f in famille or []:
        if f.get("entity_id") == eid:
            return f
    return None


def capteurs_energie(profil: dict | None) -> dict:
    """Capteurs choisis à la main pour l'énergie (carte Énergie → options.capteurs)."""
    opts = (((profil or {}).get("cartes") or {}).get("energie") or {}).get("options") or {}
    c = opts.get("capteurs") if isinstance(opts, dict) else None
    if not isinstance(c, dict):
        return {}
    return {k: v for k, v in c.items() if isinstance(v, str) and v}


def _entites_energie(dec: dict, profil: dict | None = None) -> dict:
    """Les entités utiles à la page Énergie, choisies dans la découverte."""
    fam = dec.get("familles") or {}
    pui, sol, tempo = fam.get("puissance", []), fam.get("solaire", []), fam.get("tempo", [])
    choix = capteurs_energie(profil)

    def tempo_eid(*motifs: str) -> str:
        for f in tempo:
            eid = f["entity_id"]
            if all(m in eid for m in motifs) and "visuel" not in eid:
                return eid
        return ""

    # la consommation passe avant les compteurs de production (dual_metter_power_a = solaire)
    conso = _par_id(pui, choix.get("conso")) or _choisir(
        pui, "consommation_totale", "puissance_totale", "consommation",
        "dual_metter_power_b", "linky", "total"
    )
    prod = _par_id(sol, choix.get("solaire")) or _choisir(
        sol, "corrigee", "puissance_solaire", "solaire", "solar", "pv"
    )
    prev_jour = _par_id(sol, choix.get("prevision_jour")) or next(
        (f for f in sol if "previsions_pour_aujourd_hui" in f["entity_id"]), None
    )
    prev_demain = _par_id(sol, choix.get("prevision_demain")) or next(
        (f for f in sol if "previsions_pour_demain" in f["entity_id"]), None
    )
    tarifs = {}
    for couleur in ("bleu", "blanc", "rouge"):
        tarifs[couleur] = (
            tempo_eid(f"tarif_{couleur}", "creuses"),
            tempo_eid(f"tarif_{couleur}", "pleines"),
        )
    return {
        "conso": (conso or {}).get("entity_id", ""),
        "solaire": (prod or {}).get("entity_id", "")
        if (prod or {}).get("device_class") == "power"
        else "",
        "prevision_jour": (prev_jour or {}).get("entity_id", ""),
        "prevision_demain": (prev_demain or {}).get("entity_id", ""),
        "couleur": tempo_eid("rte_tempo_couleur_actuelle")
        or tempo_eid("tarif_tempo_couleur_aujourd_hui"),
        "couleur_demain": tempo_eid("prochaine_couleur") or tempo_eid("tarif_tempo_couleur_demain"),
        "jours_bleu": tempo_eid("jours_restants", "bleu"),
        "jours_blanc": tempo_eid("jours_restants", "blanc"),
        "jours_rouge": tempo_eid("jours_restants", "rouge"),
        "tarifs": tarifs,
    }


def repartir_energie(conso_h: list[float], sol_h: list[float]) -> dict:
    """Répartit consommation et production en réseau / autoconsommé / injecté.

    Un compteur Linky donne le réseau NET (négatif en injection) ; un capteur « maison »
    donne la consommation brute, dont on retire le solaire. On tranche au signe.
    """
    reseau_net = any(v < -0.001 for v in conso_h)
    if reseau_net:
        importe = [max(0.0, v) for v in conso_h]
        injecte = [max(0.0, -v) for v in conso_h]
        auto = [max(0.0, sol_h[i] - injecte[i]) for i in range(24)]
        conso = sum(importe) + sum(auto)
    else:
        importe = [max(0.0, conso_h[i] - sol_h[i]) for i in range(24)]
        injecte = [max(0.0, sol_h[i] - conso_h[i]) for i in range(24)]
        auto = [min(conso_h[i], sol_h[i]) for i in range(24)]
        conso = sum(conso_h)
    return {
        "reseau_net": reseau_net,
        "importe": importe,
        "auto": auto,
        "injecte": injecte,
        "kwh_conso": conso,
    }


def _dans_plage_horaire(h: int, debut: int | None, fin: int | None) -> bool:
    """Vrai si l'heure `h` tombe dans [debut, fin), y compris la nuit.

    Une plage absente ou vide (debut == fin) est désactivée.
    """
    if debut is None or fin is None or debut == fin:
        return False
    if debut < fin:
        return debut <= h < fin
    return h >= debut or h < fin


def energie_jour(url: str, token: str, dec: dict, profil: dict, jour: str | None = None,
                 etats: dict | None = None) -> dict:
    """Bilan d'une journée : kWh par heure, coût Tempo, prévision solaire.

    Les capteurs viennent de la découverte (aucun nom codé en dur) : une
    installation sans solaire, sans Tempo ou sans Solcast reste lisible.
    """
    etats = etats or {}
    maintenant = datetime.now(FUSEAU)
    if jour:
        try:
            debut = datetime.fromisoformat(jour).replace(tzinfo=FUSEAU)
        except ValueError:
            debut = maintenant.replace(hour=0, minute=0, second=0, microsecond=0)
    else:
        debut = maintenant.replace(hour=0, minute=0, second=0, microsecond=0)
    fin = debut + timedelta(days=1)
    est_aujourdhui = debut.date() == maintenant.date()
    cle = debut.date().isoformat()

    cache = ENERGIE_PAGES.get(cle)
    if cache and time.time() - cache["ts"] < ENERGIE_TTL:
        return cache["data"]

    e = _entites_energie(dec, profil)
    cfg = profil.get("energie") or {}
    try:
        abonnement = float(cfg.get("abonnement_jour") or 0)
    except (TypeError, ValueError):
        abonnement = 0.0
    try:
        prix_injection = float(cfg.get("prix_injection") or 0)
    except (TypeError, ValueError):
        prix_injection = 0.0

    if not e["conso"]:
        data = {
            "jour": cle,
            "aujourdhui": est_aujourdhui,
            "indisponible": True,
            "raison": "Aucun capteur de puissance totale détecté dans Home Assistant.",
        }
        ENERGIE_PAGES[cle] = {"ts": time.time(), "data": data}
        return data

    eids = [e["conso"]] + ([e["solaire"]] if e["solaire"] else [])
    try:
        series = _historique(url, token, eids, debut, fin)
    except Exception as err:
        print(f"[dashboard] historique énergie indisponible ({err})", flush=True)
        series = {}
    conso_h = _kwh_horaires(series.get(e["conso"], []), debut, fin)
    sol_h = (
        _kwh_horaires(series.get(e["solaire"], []), debut, fin) if e["solaire"] else [0.0] * 24
    )
    # un compteur Linky donne le réseau NET (négatif en injection) ; un capteur « maison »
    # donne la consommation brute, dont on retire le solaire. On détecte le cas au signe.
    rep = repartir_energie(conso_h, sol_h)
    reseau_net = rep["reseau_net"]
    importe_h, auto_h, injecte_h = rep["importe"], rep["auto"], rep["injecte"]
    kwh_conso = rep["kwh_conso"]

    def couleur_du_jour() -> str:
        """Couleur Tempo du jour demandé : capteur du jour, historique pour un jour passé."""
        if est_aujourdhui:
            c = str(_etat_entite(url, token, e["couleur"]) or "").strip().lower()
            return c if c in ("bleu", "blanc", "rouge") else ""
        try:
            depuis = debut - timedelta(days=3)   # un jour sans changement n'apparaît pas
            serie = _historique(url, token, [e["couleur"]], depuis, fin).get(e["couleur"], [])
            vues = []
            for point in serie:
                etat = str(point.get("state") or "").strip().lower()
                if etat not in ("bleu", "blanc", "rouge"):
                    continue
                try:
                    moment = datetime.fromtimestamp(_epoch(point["last_changed"]), FUSEAU)
                except (KeyError, ValueError):
                    continue
                if moment < fin:
                    vues.append((moment, etat))
            if vues:
                return max(vues)[1]
        except Exception:
            pass
        return ""

    reglage = (profil or {}).get("energie") or {}

    def _prix(cle: str) -> float:
        try:
            return max(0.0, float(reglage.get(cle) or 0))
        except (TypeError, ValueError):
            return 0.0

    prix_kwh, prix_hc, prix_hp = _prix("prix_kwh"), _prix("prix_hc"), _prix("prix_hp")

    def _heure_reglage(cle: str, defaut: int | None) -> int | None:
        v = reglage.get(cle, defaut)
        if v in (None, ""):
            return defaut
        try:
            return max(0, min(23, int(v)))
        except (TypeError, ValueError):
            return defaut

    hc_debut = _heure_reglage("hc_debut", 22)
    hc_fin = _heure_reglage("hc_fin", 6)
    hc2_debut = _heure_reglage("hc2_debut", None)
    hc2_fin = _heure_reglage("hc2_fin", None)

    def est_heure_creuse(h: int) -> bool:
        return (
            _dans_plage_horaire(h, hc_debut, hc_fin)
            or _dans_plage_horaire(h, hc2_debut, hc2_fin)
        )

    def _prix_entite(eid: str) -> float:
        if not eid:
            return 0.0
        try:
            return float(_etat_entite(url, token, eid) or 0)
        except (TypeError, ValueError):
            return 0.0

    def tarif_generique(motif: str) -> float:
        """Capteur de tarif HC/HP sans couleur Tempo (autres fournisseurs)."""
        for f in (dec.get("familles") or {}).get("tempo", []):
            eid = f["entity_id"]
            if motif in eid and "visuel" not in eid and not any(
                c in eid for c in ("bleu", "blanc", "rouge")
            ):
                return _prix_entite(eid)
        return 0.0

    tempo_jour = couleur_du_jour()
    tarif_hc, tarif_hp = prix_hc, prix_hp
    if not tarif_hc or not tarif_hp:
        capteur_hc = capteur_hp = 0.0
        if tempo_jour:
            hc_eid, hp_eid = e["tarifs"].get(tempo_jour, ("", ""))
            capteur_hc, capteur_hp = _prix_entite(hc_eid), _prix_entite(hp_eid)
        tarif_hc = tarif_hc or capteur_hc or tarif_generique("heures_creuses")
        tarif_hp = tarif_hp or capteur_hp or tarif_generique("heures_pleines")
    if prix_kwh:
        tarif_hc = tarif_hp = prix_kwh

    # coût : on ne paie que ce qui vient du réseau
    cout = abonnement
    for h in range(24):
        cout += importe_h[h] * (tarif_hc if est_heure_creuse(h) else tarif_hp)

    # prévision solaire heure par heure (Solcast, service en lecture)
    prevision_h = [0.0] * 24
    if e["prevision_jour"]:
        try:
            corps = json.dumps(
                {"start_date_time": debut.isoformat(), "end_date_time": fin.isoformat()}
            ).encode()
            requete = urllib.request.Request(
                f"{url.rstrip('/')}/api/services/solcast_solar/query_forecast_data?return_response",
                data=corps,
                method="POST",
                headers={
                    "Authorization": f"Bearer {token}",
                    "Content-Type": "application/json",
                },
            )
            with _ouvrir(requete, timeout=15) as reponse:
                donnees = json.loads(reponse.read().decode())
            for point in (donnees.get("service_response") or {}).get("data") or []:
                try:
                    moment = datetime.fromisoformat(
                        str(point["period_start"]).replace("Z", "+00:00")
                    ).astimezone(FUSEAU)
                    if moment.date() != debut.date():
                        continue
                    prevision_h[moment.hour] += float(point.get("pv_estimate") or 0) * 0.5
                except (KeyError, TypeError, ValueError):
                    continue
        except Exception:
            pass

    def nombre(eid: str):
        try:
            return float(str(_etat_entite(url, token, eid)).replace(" ", ""))
        except (TypeError, ValueError):
            return None

    if est_aujourdhui:
        prevision_jour = nombre(e["prevision_jour"])
        prevision_demain = nombre(e["prevision_demain"])
    else:
        total = sum(prevision_h)
        prevision_jour = round(total, 2) if total > 0 else None
        prevision_demain = None

    def _watt(eid):
        if not eid:
            return None
        st = etats.get(eid)
        v = st.get("state") if st else _etat_entite(url, token, eid)
        if v is None or v == "":
            return None
        try:
            return round(float(v))
        except (TypeError, ValueError):
            return None

    # options de la carte « bilan » (ex-Repères) : consommation en direct,
    # lignes personnalisées ; repli sur « reperes » pour un profil non migré
    cartes_opt = ((profil or {}).get("cartes") or {})
    opts_rep = ((cartes_opt.get("bilan") or {}).get("options") or {})
    if not opts_rep:
        opts_rep = ((cartes_opt.get("reperes") or {}).get("options") or {})
    if not isinstance(opts_rep, dict):
        opts_rep = {}

    data = {
        "jour": cle,
        "aujourdhui": est_aujourdhui,
        "indisponible": False,
        "w": _watt(e["conso"]),
        "solaire_w": _watt(e["solaire"]),
        "direct": opts_rep.get("direct", True) is not False,
        "lignes": lignes_perso(opts_rep, etats),
        "maintenant_h": round(maintenant.hour + maintenant.minute / 60.0, 2),
        "kwh_conso": round(kwh_conso, 2),
        "reseau_net": reseau_net,
        "heures_importe": [round(v, 3) for v in importe_h],
        "heures_auto": [round(v, 3) for v in auto_h],
        "heures_injecte": [round(v, 3) for v in injecte_h],
        "kwh_solaire": round(sum(sol_h), 2),
        "cout": round(cout, 2),
        "tempo_jour": tempo_jour,
        "abonnement": abonnement,
        "tarif_hc": tarif_hc,
        "tarif_hp": tarif_hp,
        "prix_injection": prix_injection,
        "heures_conso": [round(v, 3) for v in conso_h],
        "heures_solaire": [round(v, 3) for v in sol_h],
        "prevision_heures": [round(v, 3) for v in prevision_h],
        "prevision_jour": prevision_jour,
        "prevision_demain": prevision_demain,
        "tempo_demain": _etat_entite(url, token, e["couleur_demain"]) if est_aujourdhui else None,
        # prix « en ce moment » : calculé sur la couleur du jour et les heures creuses,
        # jamais le capteur « tarif actuel » de l'intégration Tarif EDF (il retarde).
        "tarif_actuel": (
            tarif_hc if est_heure_creuse(datetime.now(FUSEAU).hour) else tarif_hp
        )
        if est_aujourdhui
        else None,
        "hc_debut": hc_debut,
        "hc_fin": hc_fin,
        "hc2_debut": hc2_debut,
        "hc2_fin": hc2_fin,
        "prix_unique": bool(prix_kwh),
        "jours_restants": {
            "bleu": _etat_entite(url, token, e["jours_bleu"]) if est_aujourdhui else None,
            "blanc": _etat_entite(url, token, e["jours_blanc"]) if est_aujourdhui else None,
            "rouge": _etat_entite(url, token, e["jours_rouge"]) if est_aujourdhui else None,
        },
    }
    ENERGIE_PAGES[cle] = {"ts": time.time(), "data": data}
    if len(ENERGIE_PAGES) > 8:
        for vieux in sorted(ENERGIE_PAGES)[:-8]:
            ENERGIE_PAGES.pop(vieux, None)
    return data


# ---- page Bourse : cours d'indices (source Yahoo Finance) -------------------

# Catalogue proposé dans les réglages de la carte ; l'utilisateur peut aussi
# chercher n'importe quel indice, ETF, devise ou crypto.
BOURSE_CATALOGUE = [
    {"symbole": "^FCHI", "nom": "CAC 40"},
    {"symbole": "^GSPC", "nom": "S&P 500"},
    {"symbole": "^IXIC", "nom": "Nasdaq Composite"},
    {"symbole": "^DJI", "nom": "Dow Jones"},
    {"symbole": "^GDAXI", "nom": "DAX"},
    {"symbole": "^STOXX50E", "nom": "Euro Stoxx 50"},
    {"symbole": "^FTSE", "nom": "FTSE 100"},
    {"symbole": "^AEX", "nom": "AEX"},
    {"symbole": "^IBEX", "nom": "IBEX 35"},
    {"symbole": "^N225", "nom": "Nikkei 225"},
    {"symbole": "^HSI", "nom": "Hang Seng"},
    {"symbole": "^KS11", "nom": "KOSPI"},
    {"symbole": "^RUT", "nom": "Russell 2000"},
    {"symbole": "^VIX", "nom": "VIX"},
    {"symbole": "BTC-USD", "nom": "Bitcoin"},
]
BOURSE_NOMS = {c["symbole"]: c["nom"] for c in BOURSE_CATALOGUE}
BOURSE_FAVORIS_DEFAUT = [
    "^FCHI", "^GSPC", "^IXIC", "^DJI", "^GDAXI", "^STOXX50E", "^N225", "BTC-USD",
]
# période affichée : (plage Yahoo, pas, durée du cache en secondes)
BOURSE_PERIODES = {
    "1D": ("1d", "5m", 60),
    "5D": ("5d", "30m", 120),
    "1M": ("1mo", "1d", 300),
    "3M": ("3mo", "1d", 300),
    "1A": ("1y", "1d", 600),
    "YTD": ("ytd", "1d", 600),
    "ALL": ("max", "1mo", 3600),
}
BOURSE_RE_SYMBOLE = re.compile(r"^[A-Za-z0-9.^=_-]{1,16}$")
BOURSE_AGENT = "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"   # Yahoo refuse l'agent de Python
BOURSE_CACHE: dict = {}          # (genre, symbole, période) -> {"ts", "data"}
BOURSE_VERROU = threading.Lock()
BOURSE_FAVORIS_MAX = 24


def _bourse_json(chemin: str, timeout: float = 10) -> dict:
    req = urllib.request.Request(
        "https://query1.finance.yahoo.com" + chemin,
        headers={"User-Agent": BOURSE_AGENT, "Accept": "application/json"},
    )
    with _ouvrir(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8", "replace"))


def _bourse_lire(rep: dict, symbole: str) -> dict:
    """Série exploitable d'une réponse `chart` : cours, référence, horodatages."""
    resultats = (rep.get("chart") or {}).get("result") or []
    if not resultats:
        raise ValueError("aucune donnée")
    res = resultats[0]
    meta = res.get("meta") or {}
    horodatages = res.get("timestamp") or []
    bougie = ((res.get("indicators") or {}).get("quote") or [{}])[0]
    cloture = bougie.get("close") or []
    ouvertures = bougie.get("open") or []
    hauts = bougie.get("high") or []
    bas = bougie.get("low") or []

    def _nombre(liste, rang, repli):
        try:
            v = liste[rang]
        except IndexError:
            return repli
        if v is None:
            return repli
        try:
            return round(float(v), 4)
        except (TypeError, ValueError):
            return repli

    # chaque point = [horodatage, ouverture, plus haut, plus bas, clôture]
    # (ouverture, haut et bas retombent sur la clôture si la source les omet)
    points: list[list] = []
    for rang, t in enumerate(horodatages):
        c = _nombre(cloture, rang, None)
        if c is None:
            continue
        try:
            points.append([
                int(t),
                _nombre(ouvertures, rang, c),
                _nombre(hauts, rang, c),
                _nombre(bas, rang, c),
                c,
            ])
        except (TypeError, ValueError):
            continue
    # séance du jour pas encore cotée : le dernier cours connu est dans meta
    if not points:
        dernier = meta.get("regularMarketPrice")
        try:
            prix = round(float(dernier), 4)
            points = [[int(meta.get("regularMarketTime") or time.time()), prix, prix, prix, prix]]
        except (TypeError, ValueError):
            raise ValueError("aucun cours") from None
    # Yahoo prolonge la séance intrajournalière avec des cours identiques après la
    # clôture (jour férié ou séance écourtée) : on s'arrête au dernier cours qui a
    # vraiment bougé, pour que la courbe ne continue pas à plat jusqu'à 17 h 30.
    granularite = str(meta.get("dataGranularity") or "")
    if granularite.endswith(("m", "h")) and len(points) > 3:
        debut_queue = len(points) - 1
        while debut_queue > 0 and points[debut_queue - 1][4] == points[-1][4]:
            debut_queue -= 1
        if 0 < debut_queue < len(points) - 2:
            points = points[: debut_queue + 1]
    valeur = points[-1][4]
    reference = meta.get("chartPreviousClose")
    if reference is None:
        reference = meta.get("previousClose")
    try:
        reference = float(reference)
    except (TypeError, ValueError):
        reference = points[0][4]
    if reference <= 0:
        reference = points[0][4]
    nom = BOURSE_NOMS.get(symbole) or meta.get("longName") or meta.get("shortName") or symbole
    nom = " ".join(str(nom).split())
    return {
        "symbole": symbole,
        "nom": nom,
        "devise": meta.get("currency") or "",
        "valeur": valeur,
        "reference": round(reference, 4),
        "variation": round((valeur - reference) / reference * 100, 2),
        "variation_abs": round(valeur - reference, 4),
        "decalage": int(meta.get("gmtoffset") or 0),
        "points": points,
    }


def _bourse_cache(cle: tuple, ttl: float, calcul) -> dict:
    """Cache simple par (genre, symbole, période) ; une panne passagère rend l'ancien point."""
    maintenant = time.time()
    with BOURSE_VERROU:
        entree = BOURSE_CACHE.get(cle)
        if entree and maintenant - entree["ts"] < ttl:
            return entree["data"]
    try:
        data = calcul()
    except Exception as err:  # noqa: BLE001 - réseau, réponse inattendue
        print(f"[jwdb] bourse {'/'.join(cle)} indisponible ({err})", flush=True)
        with BOURSE_VERROU:
            entree = BOURSE_CACHE.get(cle)
        return entree["data"] if entree else {"symbole": cle[1], "indisponible": True}
    with BOURSE_VERROU:
        BOURSE_CACHE[cle] = {"ts": maintenant, "data": data}
        if len(BOURSE_CACHE) > 96:
            for vieux in sorted(BOURSE_CACHE, key=lambda k: BOURSE_CACHE[k]["ts"])[:-96]:
                BOURSE_CACHE.pop(vieux, None)
    return data


def bourse_serie(symbole: str, periode: str) -> dict:
    """Cours d'un indice sur la période demandée (points [horodatage, cours])."""
    plage, pas, ttl = BOURSE_PERIODES[periode]

    def calcul():
        q = urllib.parse.urlencode({"range": plage, "interval": pas})
        rep = _bourse_json(
            "/v8/finance/chart/" + urllib.parse.quote(symbole, safe="") + "?" + q
        )
        return _bourse_lire(rep, symbole)

    return _bourse_cache(("S", symbole, periode), ttl, calcul)


def bourse_cotation(symbole: str) -> dict:
    """Dernier cours et variation du jour, sans la série (liste des favoris)."""
    def calcul():
        rep = _bourse_json(
            "/v8/finance/chart/" + urllib.parse.quote(symbole, safe="")
            + "?range=1d&interval=1d"
        )
        lu = _bourse_lire(rep, symbole)
        return {k: v for k, v in lu.items() if k != "points"}

    return _bourse_cache(("C", symbole), 60, calcul)


def bourse_page(indice: str, periode: str, favoris: list[str]) -> dict:
    """Tout ce qu'affiche la carte : série de l'indice choisi et cours des favoris."""
    periode = periode.upper() if isinstance(periode, str) else "1D"
    if periode not in BOURSE_PERIODES:
        periode = "1D"
    propre = lambda s: isinstance(s, str) and BOURSE_RE_SYMBOLE.match(s.strip()) is not None
    liste = [s.strip() for s in favoris if propre(s)]
    liste = list(dict.fromkeys(liste))[:BOURSE_FAVORIS_MAX] or list(BOURSE_FAVORIS_DEFAUT)
    if not propre(indice):
        indice = liste[0]
    indice = indice.strip()
    if indice not in liste:
        liste = [indice] + liste[: BOURSE_FAVORIS_MAX - 1]
    with ThreadPoolExecutor(max_workers=6) as pool:
        cotations = list(pool.map(bourse_cotation, liste))
    return {
        "indice": indice,
        "periode": periode,
        "periodes": list(BOURSE_PERIODES),
        "favoris": liste,
        "noms": {c.get("symbole"): c.get("nom") for c in cotations if c.get("nom")},
        "catalogue": BOURSE_CATALOGUE,
        "serie": bourse_serie(indice, periode),
        "cotations": cotations,
        "maj": int(time.time()),
    }


def bourse_recherche(terme: str) -> list[dict]:
    """Recherche d'un indice, d'une action, d'une devise ou d'une crypto (Yahoo)."""
    terme = " ".join(str(terme or "").split())[:48]
    if not terme:
        return []
    q = urllib.parse.urlencode({"q": terme, "quotesCount": 10, "newsCount": 0})
    rep = _bourse_json("/v1/finance/search?" + q)
    utiles = ("INDEX", "ETF", "CRYPTOCURRENCY", "CURRENCY", "EQUITY", "FUTURE")
    out: list[dict] = []
    vus: set = set()
    for q_ in rep.get("quotes") or []:
        symbole = str(q_.get("symbol") or "").strip()
        if not symbole or symbole in vus or not BOURSE_RE_SYMBOLE.match(symbole):
            continue
        if str(q_.get("quoteType") or "") not in utiles:
            continue
        vus.add(symbole)
        out.append(
            {
                "symbole": symbole,
                "nom": (" ".join(str(q_.get("shortname") or q_.get("longname") or symbole).split())),
                "type": q_.get("typeDisp") or q_.get("quoteType") or "",
                "place": q_.get("exchDisp") or "",
            }
        )
        if len(out) >= 8:
            break
    return out


# ---- page Agenda : semaine, devoirs, horaires d'école -----------------------

AGENDA_PAGES: dict = {}          # (vue, premier jour) -> {"ts", "data"}
AGENDA_PAGE_TTL = 60


def _sans_accent(txt: str) -> str:
    return "".join(
        c for c in unicodedata.normalize("NFKD", txt or "") if not unicodedata.combining(c)
    ).lower()


def _devoirs_enfants(dec: dict, profil: dict, etats: dict) -> list[dict]:
    """Devoirs à venir et moyenne, par enfant (capteurs Pronote)."""
    pron = (dec.get("familles") or {}).get("pronote", [])
    capteurs = [
        f for f in pron if "homework" in f["entity_id"] and "_period_s_" not in f["entity_id"]
    ]
    if not capteurs:
        return []
    aujourd = datetime.now(FUSEAU).date().isoformat()
    enfants = profil.get("enfants") or {}
    out = []
    for f in capteurs:
        eid = f["entity_id"]
        nom = next((n for n in enfants if _sans_accent(n) in _sans_accent(eid)), None)
        if nom is None:
            nom = (_attrs(etats, eid).get("full_name") or f.get("nom") or eid).split(" - ")[-1]
        moyenne = None
        for g in pron:
            if "overall_average" in g["entity_id"] and _sans_accent(nom) in _sans_accent(g["entity_id"]):
                moyenne = _val(etats, g["entity_id"])
                break
        items = []
        for x in _attrs(etats, eid).get("homework") or []:
            date = str(x.get("date") or "")[:10]
            if date and date < aujourd:
                continue                       # déjà passé
            texte = x.get("short_description") or x.get("description") or ""
            items.append(
                {
                    "date": date,
                    "matiere": (x.get("subject") or "")[:24],
                    "texte": texte[:180],
                    "fait": bool(x.get("done")),
                    "couleur": x.get("background_color") or "",
                }
            )
        items.sort(key=lambda x: x["date"])
        out.append({"nom": nom, "moyenne": moyenne, "items": items[:8]})
    return out


def agenda_page(url: str, token: str, dec: dict, profil: dict, brut: dict,
                vue: str = "semaine", debut: str | None = None) -> dict:
    """Agenda continu : jour, semaine, mois ou année, groupé par semaine."""
    aujourd = datetime.now(FUSEAU).date()
    if vue not in ("jour", "semaine", "mois", "annee", "liste"):
        vue = "semaine"
    try:
        ref = date.fromisoformat(debut) if debut else aujourd
    except ValueError:
        ref = aujourd
    d0, d1 = _bornes_vue(vue, ref)
    options = (((profil or {}).get("cartes") or {}).get("agenda") or {}).get("options") or {}
    cle = (
        vue,
        d0.isoformat(),
        bool(options.get("ecole_calendrier")) if isinstance(options, dict) else False,
    )
    cache = AGENDA_PAGES.get(cle)
    if cache and time.time() - cache["ts"] < AGENDA_PAGE_TTL:
        return cache["data"]

    principal = _calendrier_principal(profil)
    choix_page = choix_calendriers_page(profil)
    cals = calendriers_utiles(dec, profil, choix_page)
    cals_ecole = calendriers_ecole(dec, profil)
    priorites = priorites_agenda(
        profil, "ordre_calendrier", cle_calendriers_page(profil),
        "ecole_calendrier", "tempo_calendrier",
    )

    debut_dt = datetime.combine(d0, datetime.min.time(), tzinfo=FUSEAU)
    fin_dt = datetime.combine(d1 + timedelta(days=1), datetime.min.time(), tzinfo=FUSEAU)
    try:
        evts = (
            evenements(
                url, token, cals, debut=debut_dt, fin=fin_dt,
                masquer=_masques(profil), priorites=priorites,
            )
            if cals
            else []
        )
        evts_ecole = (
            evenements(url, token, cals_ecole, jours=2, masquer=_masques(profil))
            if cals_ecole
            else []
        )
    except Exception as err:
        print(f"[dashboard] agenda indisponible ({err})", flush=True)
        evts = []
        evts_ecole = []

    # Tempo : la couleur du jour vient du calendrier Tempo, quel que soit le
    # calendrier de l'événement affiché
    # toujours calculées : le client choisit de les afficher ou non, ce qui rend
    # la case « Indicateur couleur tempo » instantanée (plus d'attente de rechargement)
    couleurs_tempo = (
        tempo_jours(url, token, dec, True, debut_dt, fin_dt)
        if vue == "liste"
        else {}
    )
    # horaires d'école : une ligne par enfant (début → fin), pas les cours Pronote
    plages_ecole: dict = {}
    if vue == "liste" and isinstance(options, dict) and options.get("ecole_calendrier") and cals_ecole:
        try:
            evts_plage = evenements(
                url, token, cals_ecole, debut=debut_dt, fin=fin_dt, masquer=_masques(profil)
            )
        except Exception:  # noqa: BLE001 - pas d'horaires : la liste reste utilisable
            evts_plage = []
        jours_plage = [(d0 + timedelta(days=i)).isoformat() for i in range((d1 - d0).days + 1)]
        plages_ecole = plages_enfants(profil, evts_plage, jours_plage)

    par_jour: dict = {}
    for e in evts:
        par_jour.setdefault(e["jour"], []).append(e)

    jours = []
    for i in range((d1 - d0).days + 1):
        d = d0 + timedelta(days=i)
        iso = d.isoformat()
        evs = par_jour.get(iso, [])
        # mois, année et liste : seulement les jours remplis (et aujourd'hui)
        if vue in ("mois", "annee", "liste") and not evs and d != aujourd:
            continue
        libelle = f"{JOURS_LONGS[d.weekday()]} - {d.day}"
        liste = [
            {
                "titre": e["titre"],
                "heure": e["debut"][11:16] if len(e["debut"]) > 10 else "",
                "fin": e["fin"][11:16] if len(e["fin"]) > 10 else "",
                "calendrier": e.get("calendrier", ""),
                "calendrier_id": e.get("entite", ""),
                "lieu": e.get("lieu", ""),
                "principal": e.get("entite") == principal,
                "journee": len(e["debut"]) <= 10,
                "passe": bool(e.get("passe")),
                "priorite": e.get("priorite", 99),
            }
            for e in evs
        ]
        for pl in plages_ecole.get(iso, []):
            liste.append(
                {
                    "titre": pl["nom"],
                    "heure": pl["debut"],
                    "fin": pl["fin"],
                    "calendrier": "Horaires d'école",
                    "principal": False,
                    "journee": False,
                    "couleur": pl["couleur"],
                    "ecole": True,
                    "priorite": priorites.get("ecole", 99),
                }
            )
        liste.sort(key=lambda e: (e.get("priorite", 99), e["heure"] or "99"))
        lundi = d - timedelta(days=d.weekday())
        jours.append(
            {
                "jour": iso,
                "libelle": libelle,
                "jour_court": JOURS_LONGS[d.weekday()],
                "num": d.day,
                "mois_court": MOIS_COURTS[d.month - 1],
                "tempo": couleurs_tempo.get(iso, ""),
                "aujourdhui": d == aujourd,
                "semaine": lundi.isoformat(),
                "semaine_libelle": _libelle_semaine(lundi),
                "evenements": liste,
            }
        )

    semaines: list[dict] = []
    for j in jours:
        if not semaines or semaines[-1]["cle"] != j["semaine"]:
            semaines.append(
                {"cle": j["semaine"], "libelle": j["semaine_libelle"], "jours": []}
            )
        semaines[-1]["jours"].append(j)

    data = {
        "vue": vue,
        "debut": d0.isoformat(),
        "fin": d1.isoformat(),
        "indisponible": False,
        "sans_calendriers": choix_page == [],
        "jours": jours,
        "semaines": semaines,
        "devoirs": _devoirs_enfants(dec, profil, _etats(brut)),
        "ecole": enfants_plages(profil, evts_ecole),
    }
    AGENDA_PAGES[cle] = {"ts": time.time(), "data": data}
    if len(AGENDA_PAGES) > 8:  # mémoire bornée
        for k in sorted(AGENDA_PAGES, key=lambda k: AGENDA_PAGES[k]["ts"])[:-8]:
            AGENDA_PAGES.pop(k, None)
    return data


# ---- page Caméras : images instantanées, servies par le serveur -------------

def cameras_utiles(dec: dict) -> list[dict]:
    """Les vraies caméras (jamais les cartes des robots aspirateurs)."""
    return [
        c
        for c in (dec.get("familles") or {}).get("cameras", [])
        if str(c.get("entity_id", "")).startswith("camera.")
    ]


def camera_image(url: str, token: str, eid: str) -> tuple[str, bytes]:
    """Image instantanée d'une caméra - le jeton reste sur le serveur."""
    req = urllib.request.Request(
        f"{url.rstrip('/')}/api/camera_proxy/{eid}", headers={"Authorization": f"Bearer {token}"}
    )
    with _ouvrir(req, timeout=12) as r:
        return (r.headers.get("Content-Type") or "image/jpeg"), r.read()


def _plan_etages(plan: dict) -> list[dict]:
    """Liste normalisée des étages d'un plan (legacy `pieces` = un seul RDC)."""
    etages = plan.get("etages")
    if isinstance(etages, list) and etages:
        out = []
        for i, e in enumerate(etages):
            if not isinstance(e, dict):
                continue
            eid = e.get("id") if isinstance(e.get("id"), str) and e["id"] else f"etage_{i + 1}"
            nom = e.get("nom") if isinstance(e.get("nom"), str) and e["nom"] else f"Étage {i + 1}"
            pieces = e.get("pieces") if isinstance(e.get("pieces"), list) else []
            out.append({"id": eid, "nom": nom, "pieces": pieces})
        if out:
            return out
    pieces = plan.get("pieces") if isinstance(plan.get("pieces"), list) else []
    return [{"id": "rdc", "nom": "RDC", "pieces": pieces}]


def entites_lampes_plan(plan: dict) -> set[str]:
    """Toutes les entités déclarées comme lampes, tous étages confondus."""
    lampes: set[str] = set()
    for etage in plan.get("etages") or []:
        if not isinstance(etage, dict):
            continue
        for piece in etage.get("pieces") or []:
            if isinstance(piece, dict):
                lampes.update(e for e in (piece.get("lampes") or []) if isinstance(e, str))
    for piece in plan.get("pieces") or []:
        if isinstance(piece, dict):
            lampes.update(e for e in (piece.get("lampes") or []) if isinstance(e, str))
    return lampes


def lampes_du_plan(profil: dict, etats: dict) -> list[dict]:
    """Toutes les lampes déclarées dans le plan, prises connectées comprises."""
    plan = plan_donnees(profil or {}, etats)
    return [
        lam
        for etage in plan.get("etages", [])
        for piece in etage.get("pieces", [])
        for lam in piece.get("lampes", [])
    ]


def commande(etats: dict, eid: str, nom: str | None = None,
             piece: str | None = None) -> dict:
    """Un appareil pilotable : nom, état et capacités, pour un bouton de carte."""
    s = etats.get(eid) or {}
    attrs = s.get("attributes") or {}
    modes = attrs.get("supported_color_modes") or []
    couleur = any(m in ("hs", "rgb", "rgbw", "rgbww", "xy") for m in modes)
    kelvin = None
    bas, haut = attrs.get("min_color_temp_kelvin"), attrs.get("max_color_temp_kelvin")
    if isinstance(bas, (int, float)) and isinstance(haut, (int, float)) and haut > bas:
        kelvin = [int(bas), int(haut)]
    lum = attrs.get("brightness")
    return {
        "entite": eid,
        "nom": nom or attrs.get("friendly_name")
               or eid.split(".", 1)[-1].replace("_", " ").title(),
        "on": s.get("state") == "on",
        "piece": piece,
        "luminosite": round(lum / 255 * 100) if isinstance(lum, (int, float)) else None,
        "couleur": couleur,
        "kelvin": kelvin,
        "kelvin_actuel": attrs.get("color_temp_kelvin"),
    }


def plan_donnees(profil: dict, etats: dict) -> dict:
    """Le plan du profil, enrichi des valeurs réelles de Home Assistant.

    Un plan sans `etages` reste un RDC unique : la compatibilité des profils
    existants est assurée. `pieces` reste la pièce de l'étage actif pour les
    appelants historiques ; `etages` contient tous les étages enrichis.
    """
    plan = profil.get("plan") or {}
    etages_bruts = _plan_etages(plan)
    etages = []
    for etage in etages_bruts:
        pieces = []
        for p in etage["pieces"]:
            temp = _val(etats, p["temperature"]) if p.get("temperature") else None
            hum = _val(etats, p["humidite"]) if p.get("humidite") else None
            positions = p.get("lampes_pos") or []
            lampes = []
            for i, eid in enumerate(p.get("lampes") or []):
                s = etats.get(eid) or {}
                attrs = s.get("attributes") or {}
                modes = attrs.get("supported_color_modes") or []
                couleur = any(m in ("hs", "rgb", "rgbw", "rgbww", "xy") for m in modes)
                kelvin = None
                bas, haut = attrs.get("min_color_temp_kelvin"), attrs.get("max_color_temp_kelvin")
                if isinstance(bas, (int, float)) and isinstance(haut, (int, float)) and haut > bas:
                    kelvin = [int(bas), int(haut)]
                lum = attrs.get("brightness")
                lampes.append(
                    {
                        "entite": eid,
                        "nom": attrs.get("friendly_name") or eid.split(".", 1)[-1].replace("_", " ").title(),
                        "on": s.get("state") == "on",
                        "pos": positions[i] if i < len(positions) else None,
                        "luminosite": round(lum / 255 * 100) if isinstance(lum, (int, float)) else None,
                        "couleur": couleur,
                        "kelvin": kelvin,
                        "kelvin_actuel": attrs.get("color_temp_kelvin"),
                        "rgb": list(attrs["rgb_color"]) if isinstance(attrs.get("rgb_color"), (list, tuple)) else None,
                    }
                )
            pieces.append(
                {
                    "cle": p["cle"],
                    "nom": p["nom"],
                    "x": p["x"],
                    "y": p["y"],
                    "w": p["w"],
                    "h": p["h"],
                    "temp": temp,
                    "hum": hum,
                    "temperature": p.get("temperature") or "",
                    "humidite": p.get("humidite") or "",
                    "textes_pos": p.get("textes_pos") or {},
                    "angles": p.get("angles") or {},
                    "lampes": lampes,
                }
            )
        etages.append({"id": etage["id"], "nom": etage["nom"], "pieces": pieces})
    actif = plan.get("actif")
    if not any(e["id"] == actif for e in etages):
        actif = etages[0]["id"]
    active = next(e for e in etages if e["id"] == actif)
    return {
        "grille": plan.get("grille", 10),
        "texte": plan.get("texte", 1.0),
        "pieces": active["pieces"],
        "etages": etages,
        "actif": actif,
        "mode": plan.get("mode") if plan.get("mode") in ("selection", "tous") else "selection",
    }


def _options_agenda(profil: dict | None) -> dict:
    opts = (((profil or {}).get("cartes") or {}).get("agenda") or {}).get("options") or {}
    return opts if isinstance(opts, dict) else {}


def ordre_agenda(profil: dict | None, cle_ordre: str, cle_calendriers: str,
                 extra_ecole: str, extra_tempo: str) -> list[str]:
    """Ordre effectif des éléments d'une colonne (calendriers + extras).

    `ordre_programme` / `ordre_calendrier` mémorisent l'ordre des coches, y
    compris « Horaires écoles » (`ecole`) et Tempo (`tempo`). Les anciens
    profils n'ont pas ces listes : on repart de l'ordre des calendriers puis
    des extras, comme avant.
    """
    opts = _options_agenda(profil)
    cals = opts.get(cle_calendriers)
    cals = [c for c in cals if isinstance(c, str)] if isinstance(cals, list) else []
    ordre = opts.get(cle_ordre)
    ordre = [x for x in ordre if isinstance(x, str)] if isinstance(ordre, list) else []
    for eid in cals:
        if eid not in ordre:
            ordre.append(eid)
    if opts.get(extra_ecole) and "ecole" not in ordre:
        ordre.append("ecole")
    if opts.get(extra_tempo) and "tempo" not in ordre:
        ordre.append("tempo")
    permis = set(cals)
    if opts.get(extra_ecole):
        permis.add("ecole")
    if opts.get(extra_tempo):
        permis.add("tempo")
    return [x for x in dict.fromkeys(ordre) if x in permis]


def cle_calendriers_page(profil: dict | None) -> str:
    """Clé des calendriers de la page Calendrier (repli sur Agenda)."""
    opts = _options_agenda(profil)
    return "calendriers_calendrier" if isinstance(opts.get("calendriers_calendrier"), list) else "calendriers"


def priorites_agenda(profil: dict | None, cle_ordre: str, cle_calendriers: str,
                     extra_ecole: str, extra_tempo: str) -> dict[str, int]:
    return {
        cle: rang
        for rang, cle in enumerate(
            ordre_agenda(profil, cle_ordre, cle_calendriers, extra_ecole, extra_tempo)
        )
    }


def choix_calendriers(profil: dict | None) -> list[str] | None:
    """Calendriers choisis pour la carte « Agenda » (option de carte).

    `None` = réglage absent (utiliser les calendriers par défaut) ; une liste
    vide est un choix explicite : aucun calendrier. L'ordre suit
    `ordre_programme` (ordre des coches), sinon celui de `calendriers`.
    """
    opts = _options_agenda(profil)
    choix = opts.get("calendriers")
    if not isinstance(choix, list):
        return None
    ordre = ordre_agenda(
        profil, "ordre_programme", "calendriers", "ecole_programme", "tempo_programme"
    )
    return [c for c in ordre if c not in ("ecole", "tempo")]


def choix_calendriers_page(profil: dict | None) -> list[str] | None:
    """Calendriers choisis pour la vue Calendrier ; repli sur « Agenda »."""
    opts = _options_agenda(profil)
    cle = cle_calendriers_page(profil)
    if not isinstance(opts.get(cle), list):
        return choix_calendriers(profil)
    ordre = ordre_agenda(
        profil, "ordre_calendrier", cle, "ecole_calendrier", "tempo_calendrier"
    )
    return [c for c in ordre if c not in ("ecole", "tempo")]


def calendriers_ecole(dec: dict, profil: dict | None) -> list[dict]:
    """Calendriers choisis dans Réglages → Horaires d'école (enfant → calendrier)."""
    cal = (dec.get("familles") or {}).get("calendriers", [])
    par_id = {c["entity_id"]: c for c in cal}
    voulus: list[dict] = []
    for eid in (profil or {}).get("enfants", {}).values():
        c = par_id.get(eid)
        if c and all(v["entity_id"] != eid for v in voulus):
            voulus.append(c)
    return voulus


def calendriers_utiles(dec: dict, profil: dict | None, choix: list[str] | None = None) -> list[dict]:
    """Calendriers de la carte « Agenda », jamais ceux de l'école par défaut."""
    cal = (dec.get("familles") or {}).get("calendriers", [])
    par_id = {c["entity_id"]: c for c in cal}
    if choix is not None:
        return [par_id[eid] for eid in choix if eid in par_id]
    voulus: list[dict] = []
    if profil:
        for eid in list(profil.get("agendas") or []):
            c = par_id.get(eid)
            if c and all(v["entity_id"] != eid for v in voulus):
                voulus.append(c)
    if voulus:
        return voulus
    ecole = {c["entity_id"] for c in calendriers_ecole(dec, profil)}
    autres = [
        c
        for c in cal
        if c["entity_id"] not in ecole
        and not any(m in c["entity_id"] for m in ("jours_feries", "numero_de_semaine", "tempo"))
    ]
    return autres or cal


def lignes_perso(opts: dict | None, etats: dict) -> list[dict]:
    """Lignes personnalisées d'une carte : texte libre ou entité + gabarit."""
    out: list[dict] = []
    for ligne in (opts or {}).get("lignes") or []:
        if not isinstance(ligne, dict):
            continue
        typ = ligne.get("type")
        if typ == "texte":
            texte = str(ligne.get("texte") or "").strip()
            if texte:
                out.append(
                    {
                        "texte": texte[:80],
                        "detail": str(ligne.get("detail") or "")[:80],
                        "type": "perso",
                    }
                )
        elif typ == "entite":
            eid = str(ligne.get("entite") or "").strip()
            s = etats.get(eid)
            if not s:
                continue
            valeur = s.get("state")
            if valeur in (None, "", "unavailable", "unknown"):
                continue
            attrs = s.get("attributes") or {}
            nom = attrs.get("friendly_name") or eid
            unite = attrs.get("unit_of_measurement") or ""
            if str(valeur) in ("on", "off"):
                valeur = etat_fr(valeur, eid.split(".")[0])
            gabarit = str(ligne.get("gabarit") or "{nom} : {valeur} {unite}")
            texte = (
                gabarit.replace("{nom}", str(nom))
                .replace("{valeur}", str(valeur))
                .replace("{unite}", str(unite))
            ).strip()
            if texte:
                out.append(
                    {
                        "texte": texte[:80],
                        "detail": str(ligne.get("detail") or "")[:80],
                        "type": "perso",
                    }
                )
    return out


SUFFIXES_PILE = (" battery level", " niveau de batterie", " niveau batterie",
                 " batterie", " battery")


def _nom_pile(nom: str) -> str:
    """« TEMP SALON Batterie » → « TEMP SALON » : le mot pile est déjà dans la carte."""
    n = " ".join(str(nom).split())
    for suf in SUFFIXES_PILE:
        if n.lower().endswith(suf) and len(n) > len(suf) + 1:
            n = n[: -len(suf)].strip()
    return n


def piles_donnees(dec: dict, etats: dict) -> list[dict]:
    """Toutes les entités à pile, de la plus faible à la plus chargée.

    Le niveau vient de l'état courant ; à défaut, de l'inventaire de découverte.
    Les entités sans niveau lisible (unavailable, unknown) sont écartées.
    """
    familles = dec.get("familles") or {}
    # la batterie de traction d'un véhicule n'est pas une pile à remplacer
    exclues = {
        eid
        for v in familles.get("vehicules") or []
        for eid in (v.get("batteries") or [])
    }
    out: list[dict] = []
    vus: set[str] = set()
    for f in familles.get("batteries") or []:
        eid = f.get("entity_id")
        if not eid or eid in exclues:
            continue
        st = etats.get(eid) or {}
        attrs = st.get("attributes") or {}
        brut = st.get("state", f.get("etat"))
        try:
            niveau = float(str(brut).replace(",", "."))
        except (TypeError, ValueError):
            continue
        nom = _nom_pile(attrs.get("friendly_name") or f.get("nom") or eid)
        if nom.lower() in vus:   # deux entités pour le même appareil
            continue
        vus.add(nom.lower())
        out.append(
            {
                "entite": eid,
                "nom": " ".join(str(nom).split()),
                "piece": f.get("piece"),
                "niveau": max(0, min(100, int(round(niveau)))),
            }
        )
    out.sort(key=lambda x: (x["niveau"], x["nom"].lower()))
    return out


def vehicule_etat(v: dict) -> dict:
    """État lisible d'un véhicule, une seule source pour la carte et « La maison parle »."""
    soc = "" if v.get("batterie") in (None, "", "unavailable", "unknown") else fr(v.get("batterie"), 0)
    km = "" if v.get("autonomie") in (None, "", "unavailable", "unknown") else fr(v.get("autonomie"), 0)
    etat_brut = str(v.get("charge") or "").lower()
    statut = str(v.get("statut_recharge") or v.get("statut") or "").lower()
    watts = _nombre(v.get("puissance_charge"))
    if statut:
        # le statut détaillé fait foi : l'indicateur binaire ne dit que « pistolet branché »
        en_charge = statut in ("charging", "charging_ac", "charging_dc")
        programme = statut == "scheduled_charging"
    else:
        en_charge = etat_brut == "charging" or (
            etat_brut in ("on", "true") and watts is not None and watts >= 50
        )
        programme = "scheduled" in etat_brut
    branchee = en_charge or programme or statut in (
        "plugged_in", "connecting", "charging_finished", "charging_stopped",
        "not_charging", "v2l_adapter_connected",
    ) or etat_brut in ("on", "true", "scheduled", "finished", "full")
    debut, fin = _heure(v.get("debut_charge")), _heure(v.get("fin_charge"))
    cible = _nombre(v.get("soc_cible"))
    cible_txt = None
    if en_charge:
        etat = "en charge"
        if cible:
            cible_txt = f"{fr(cible, 0)} %"
        elif str(v.get("mode_charge") or "").lower() == "until_scheduled_time" and fin:
            cible_txt = fin
    elif programme:
        etat = "charge programmée"
    elif statut == "charging_finished" or "finished" in etat_brut or "full" in etat_brut:
        etat = "charge terminée"
    elif branchee:
        etat = "branchée"
    else:
        etat = "non branchée"
    morceaux = [f"{etat} → {cible_txt}" if cible_txt else etat]
    if en_charge and watts is not None and watts >= 50:
        morceaux.append(f"{fr(watts / 1000, 1)} kW")
    if debut and fin:
        morceaux.append(f"{debut} - {fin}")
    elif debut:
        morceaux.append(f"départ {debut}")
    if km:
        morceaux.append(f"{km} km")
    return {
        "soc": soc,
        "km": km,
        "etat": etat,
        "cible": cible_txt,
        "plage": f"{debut} - {fin}" if debut and fin else (debut or ""),
        "debut": debut,
        "fin": fin,
        "en_charge": en_charge,
        "programme": programme,
        "branchee": branchee,
        "watts": watts,
        "ico": "charge" if en_charge else ("horloge" if programme else "prise"),
        "morceaux": morceaux,
    }


def faits_maison(d: dict, profil: dict | None, etats: dict) -> list[dict]:
    """Les faits de la carte « La maison parle », selon les options du profil."""
    opts = (((profil or {}).get("cartes") or {}).get("maison") or {}).get("options") or {}
    sources = opts.get("sources")
    if not isinstance(sources, dict):
        sources = {}
    faits: list[dict] = []

    if sources.get("vehicule", True):
        v = d.get("vehicule")
        if v:
            e = vehicule_etat(v)
            electrique = v.get("electrique", True)
            if e["soc"] or e["branchee"]:
                faits.append(
                    {
                        "texte": f"{v['nom']} - {e['soc']} %" if e["soc"] else v["nom"],
                        "detail": " · ".join(e["morceaux"]),
                        "type": "vehicule" if e["branchee"] else "",
                        "ico": e["ico"],
                        # La ligne montre la voiture (électrique avec éclair et
                        # prise, thermique sans) ; l'état reste dans le détail.
                        "icone": "vehicule" if electrique else "voiture",
                        "pulse": bool(e["en_charge"] and electrique),
                        "branchee": bool(e["branchee"]),
                        "plage": e["plage"],
                    }
                )

    if sources.get("agenda", True):
        if d.get("agenda") and d["agenda"].get("evenements"):
            evs = [
                x
                for x in d["agenda"]["evenements"]
                if not x.get("passe") and not _evenement_passe(x)
            ]
            if evs:
                e = next((x for x in evs if len(x.get("debut", "")) > 10), evs[0])
                h = e["debut"][11:16].replace(":", " h ") if len(e["debut"]) > 10 else ""
                jour = ""
                if e.get("jour"):
                    auj = datetime.now(FUSEAU).date()
                    demain = (auj + timedelta(days=1)).isoformat()
                    if e["jour"] == auj.isoformat():
                        jour = "aujourd'hui"
                    elif e["jour"] == demain:
                        jour = "demain"
                    else:
                        jour = f"{e['jour'][8:10]}/{e['jour'][5:7]}"
                faits.append(
                    {
                        "texte": f"À venir : {e['titre']}",
                        "detail": " · ".join(x for x in (jour, h) if x),
                        "type": "rdv",
                    }
                )

    if sources.get("piles", True):
        try:
            seuil = int(opts.get("seuil_piles", 20))
        except (TypeError, ValueError):
            seuil = 20
        # seules les piles cochées dans la carte Piles sont surveillées
        opt_piles = (((profil or {}).get("cartes") or {}).get("piles") or {}).get("options") or {}
        choix = opt_piles.get("entites") if isinstance(opt_piles, dict) else None
        surveillees = d.get("piles") or []
        if isinstance(choix, list) and choix:
            gardees = {str(x) for x in choix}
            surveillees = [p for p in surveillees if p["entite"] in gardees]
        faibles = [p for p in surveillees if p["niveau"] <= seuil]
        for p in faibles[:6]:   # la carte les fait tourner sur une seule ligne
            faits.append(
                {
                    "texte": f"Pile faible : {p['nom']}",
                    "detail": f"{p['niveau']} %",
                    "type": "pile",
                }
            )

    faits.extend(lignes_perso(opts, etats))
    # le panneau ajoute ses propres lignes (citation du jour) puis coupe au
    # nombre demandé : on lui laisse donc de la marge ici.
    return faits[:12]


def construire_donnees(
    brut: dict, dec: dict, url: str, token: str, agenda: list[dict] | None = None,
    profil: dict | None = None, ecole: list[dict] | None = None,
) -> dict:
    etats = _etats(brut)
    fam = dec["familles"]
    d: dict = {}

    # météo
    if fam.get("meteo"):
        eid = fam["meteo"][0]["entity_id"]
        a = _attrs(etats, eid)
        d["meteo"] = {
            "temperature": a.get("temperature"),
            "etat": METEOS.get(_val(etats, eid) or "", _val(etats, eid) or "-"),
            "vent": a.get("wind_speed"),
            "humidite": a.get("humidity"),
        }

    # énergie - mêmes capteurs que la page Énergie, choix du profil prioritaire
    e = _entites_energie(dec, profil)
    # La prévision n'a pas de repli : un compteur d'énergie solaire cumulé
    # n'est pas une prévision. Sans capteur de prévision, la carte n'affiche rien.
    prev_eid = e["prevision_jour"]
    if e["conso"] or e["solaire"]:
        d["energie"] = {
            "w": _val(etats, e["conso"]) if e["conso"] else None,
            "solaire_w": _val(etats, e["solaire"]) if e["solaire"] else None,
            "prevision": _val(etats, prev_eid) if prev_eid else None,
            "barres": ENERGIE_CACHE["barres"],
            "barres_auto": ENERGIE_CACHE["auto"],
            "barres_injecte": ENERGIE_CACHE["injecte"],
        }

    # lampes
    lampes = fam.get("lampes", [])
    d["lampes"] = {
        "total": len(lampes),
        "allumees": sum(1 for f in lampes if f["etat"] == "on"),
        "liste": [commande(etats, f["entity_id"], f["nom"], f.get("piece")) for f in lampes],
    }
    # le compte suit le PLAN : les prises connectées qu'on y a déclarées comme lampes comptent aussi
    lampes_plan = lampes_du_plan(profil or {}, etats)
    if lampes_plan:
        d["lampes"]["total"] = len(lampes_plan)
        d["lampes"]["allumees"] = sum(1 for lam in lampes_plan if lam["on"])
        d["lampes"]["liste"] = [
            commande(etats, lam["entite"], lam["nom"]) for lam in lampes_plan
        ]

    # tempo : mêmes capteurs que la page Énergie (couleur du jour et de demain)
    tempo = fam.get("tempo", [])
    if e["couleur"] or e["couleur_demain"] or tempo:
        d["tempo"] = {
            "jour": _val(etats, e["couleur"]),
            "demain": _val(etats, e["couleur_demain"]),
        }

    # véhicule (découverte + choix manuels du profil)
    d["vehicule"] = vehicule_donnees(dec, etats, profil)

    # devoirs / moyennes
    pron = fam.get("pronote", [])
    if pron:
        eleves = {}
        enfants = profil.get("enfants") or {} if isinstance(profil, dict) else {}
        for f in pron:
            eid = f["entity_id"]
            nom = next((n for n in enfants if _sans_accent(n) in _sans_accent(eid)), None)
            if nom is None:
                nom = (_attrs(etats, eid).get("full_name") or "").strip()
            if not nom:
                morceaux = (f.get("nom") or eid).split(" - ")
                nom = morceaux[-1].strip() if len(morceaux) > 1 else morceaux[0]
            if eid.endswith("_homework"):
                eleves.setdefault(nom, {})["devoirs"] = f["etat"]
            elif "overall_average" in eid:
                eleves.setdefault(nom, {})["moyenne"] = f["etat"]
        d["devoirs"] = {"eleves": [{"nom": k, **v} for k, v in sorted(eleves.items())]}

    # pièces (températures par pièce)
    pieces = []
    for p in dec["pieces"]:
        temp = None
        for f in fam.get("temperatures", []):
            if f["piece"] == p["nom"] and not f.get("systeme"):
                temp = f["etat"]
                break
        pieces.append(
            {
                "nom": p["nom"],
                "temperature": temp,
                "lampes": p["lampes"],
                "entites": p["entites"],
            }
        )
    d["pieces"] = pieces

    # agenda - les calendriers du profil (agenda + école), sinon tous sauf le bruit
    cal = fam.get("calendriers", [])
    choix = choix_calendriers(profil)
    utiles = calendriers_utiles(dec, profil, choix)
    opts_agenda = _options_agenda(profil)
    priorites = priorites_agenda(
        profil, "ordre_programme", "calendriers", "ecole_programme", "tempo_programme"
    )
    # « Horaires écoles » dans Agenda = uniquement les plages début → fin,
    # ajoutées plus bas avec plages_enfants(). Ne jamais ajouter les calendriers
    # d'école à `utiles` ici : cela afficherait tout l'emploi du temps Pronote.
    evts: list[dict] = []
    if cal:
        if agenda is None:
            evts = evenements(
                url, token, utiles, masquer=_masques(profil), priorites=priorites
            )
            debut_tempo = datetime.combine(
                datetime.now(FUSEAU).date(), datetime.min.time(), tzinfo=FUSEAU
            )
            AGENDA_CACHE.update(
                ts=time.time(),
                evenements=evts,
                choix=tuple(choix or []),
                tempo=tempo_jours(
                    url,
                    token,
                    dec,
                    True,
                    debut_tempo,
                    debut_tempo + timedelta(days=21),
                ),
            )
        else:
            evts = agenda
        d["agenda"] = {
            "calendriers": len(cal),
            # liste vide choisie explicitement : la carte doit le dire, pas afficher
            # « Rien de prévu » (qui laisserait croire à un agenda vide)
            "sans_calendriers": choix == [],
            "evenements": evts[:12],
            "jours": jours_agenda(evts, 1, None),
            # même présentation que la carte Calendrier : pastille du jour + tâches
            # « Agenda » ne montre que la journée en cours
            "liste": jours_liste(
                evts,
                1,
                _calendrier_principal(profil),
                AGENDA_CACHE.get("tempo") or {},
            ),
        }
    # école : ses propres calendriers, indépendants de l'Agenda
    cals_ecole = calendriers_ecole(dec, profil)
    evts_ecole: list[dict] = []
    if cals_ecole:
        if ecole is None:
            evts_ecole = evenements(url, token, cals_ecole, masquer=_masques(profil))
            ECOLE_CACHE.update(
                ts=time.time(),
                evenements=evts_ecole,
                choix=tuple(c["entity_id"] for c in cals_ecole),
            )
        else:
            evts_ecole = ecole
    d["enfants"] = enfants_plages(profil or {}, evts_ecole)
    if opts_agenda.get("ecole_programme") and d.get("agenda"):
        liste_jour = d["agenda"].get("liste") or []
        if liste_jour:
            aujourd = datetime.now(FUSEAU).date().isoformat()
            demain = (datetime.now(FUSEAU).date() + timedelta(days=1)).isoformat()
            plages = plages_enfants(profil or {}, evts_ecole, [aujourd, demain])
            liste_jour[0]["evenements"].extend(
                lignes_horaires_ecole(
                    plages, aujourd, demain, priorite=priorites.get("ecole", 99)
                )
            )
            liste_jour[0]["evenements"].sort(key=lambda e: (e.get("priorite", 99), e["heure"] or "99"))

    d["piles"] = piles_donnees(dec, etats)

    d["maison"] = {"faits": faits_maison(d, profil, etats)}

    # listes génériques : prises, climats, médias, caméras
    d["prises"] = {
        "liste": [
            {**commande(etats, f["entity_id"], f["nom"], f.get("piece")), "etat": f["etat"]}
            for f in fam.get("prises", [])
        ]
    }
    d["cameras"] = {
        "liste": [{"nom": f["nom"], "etat": f["etat"]} for f in fam.get("cameras", [])]
    }
    return d


TYPES_CONNUS = (
    "accueil", "maison", "energie", "agenda", "ecole",
    "piles", "lampes", "prises", "cameras", "vehicule", "plan", "citation",
    "courbe", "bilan", "semaine", "devoirs_page", "bourse", "vide",
)


def rendre_cartes(donnees: dict, dec: dict, actives: list[str]) -> list[dict]:
    """Transforme les données en cartes prêtes à afficher (le client ne calcule rien)."""
    dispo = {c["id"]: c for c in dec["cartes"]}
    # Une carte retirée du produit (présence, climat, aspirateur, médias) ne doit
    # pas laisser un emplacement « données indisponibles » dans un profil ancien.
    connues = set(dispo) | set(TYPES_CONNUS)
    out = []
    for cid in actives:
        if cid not in connues:
            continue
        info = dispo.get(cid, {})
        titre = info.get("titre", cid)
        raison = info.get("raison", "")
        d = donnees or {}
        carte = {"id": cid, "titre": titre, "type": "vide", "gros": "", "sous": raison, "lignes": [], "note": None, "extra": {}}

        if cid == "accueil":
            carte.update(
                type="accueil",
                sous="",
                extra={
                    "meteo": d.get("meteo") or {},
                    "tempo": d.get("tempo") or {},
                    "lampes": d.get("lampes") or {},
                },
            )
        elif cid == "maison" and d.get("maison"):
            faits = d["maison"]["faits"]
            carte.update(type="maison", extra={"faits": faits})
        elif cid == "energie" and d.get("energie"):
            e = d["energie"]
            w = e.get("w")
            try:
                w_num = float(w) if w is not None else None
            except (TypeError, ValueError):
                w_num = None
            carte.update(
                type="energie",
                gros=f"{fr(w_num, 0)} W" if w_num is not None else "-",
                sous="injection" if w_num is not None and w_num < 0 else "soutirage",
                extra={
                    "w": w_num,
                    "solaire": e.get("solaire_w"),
                    "prevision": e.get("prevision"),
                    "barres": e.get("barres") or [],
                    "barres_auto": e.get("barres_auto") or [],
                    "barres_injecte": e.get("barres_injecte") or [],
                },
            )
        elif cid == "lampes" and d.get("lampes"):
            l = d["lampes"]
            carte.update(type="boutons", sous=f"{l['allumees']} allumée(s) sur {l['total']}",
                         extra={"items": l["liste"], "genre": "lampes"})
        elif cid == "piles" and d.get("piles"):
            carte.update(type="piles", extra={"piles": d["piles"]})
        elif cid == "vehicule" and d.get("vehicule"):
            v = d["vehicule"]
            carte.update(type="vehicule", extra={**v, **vehicule_etat(v)})
        elif cid == "ecole":
            carte.update(type="ecole", extra={"enfants": d.get("enfants") or []})
        elif cid == "agenda" and d.get("agenda"):
            carte.update(
                type="agenda",
                extra={
                    "jours": d["agenda"].get("jours", []),
                    "liste": d["agenda"].get("liste", []),
                    # aucune case cochée dans Réglages → la carte le dit au lieu
                    # d'afficher « Rien de prévu », qui ferait croire à un agenda vide
                    "sans_calendriers": bool(d["agenda"].get("sans_calendriers")),
                },
            )
        elif cid == "prises" and d.get("prises"):
            lst = d["prises"]["liste"]
            allumees = sum(1 for x in lst if x.get("on"))
            if not lst:
                carte.update(type="vide", sous="aucune prise détectée")
            else:
                carte.update(type="boutons", sous=f"{allumees} allumée(s) sur {len(lst)}",
                             extra={"items": lst, "genre": "prises"})
        elif cid == "cameras" and d.get("cameras") is not None:
            lst = d[cid].get("liste", [])
            if not lst:
                carte.update(type="vide", sous="aucune entité détectée")
            else:
                lignes = [[x["nom"], etat_fr(x.get("etat"))] for x in lst[:8]]
                carte.update(type="liste", sous=f"{len(lst)} appareil(s)", lignes=lignes)
        elif cid == "plan":
            carte.update(type="plan", sous="")
        else:
            carte.update(type="vide", sous=raison or "Données indisponibles : vérifie Home Assistant")

        out.append(carte)
    return out


def listes_entites(brut: dict) -> dict:
    """Entités proposables dans l'éditeur : thermomètres, humidité, lampes/prises."""
    etats = {s["entity_id"]: s for s in (brut.get("states") or [])}
    noms = {
        e["entity_id"]: e.get("name") or e.get("original_name") or e["entity_id"]
        for e in (brut.get("entities") or [])
    }

    def nom(eid):
        attrs = (etats.get(eid) or {}).get("attributes") or {}
        return attrs.get("friendly_name") or noms.get(eid) or eid

    temps, hums, lampes, puiss, energies = [], [], [], [], []
    for eid, s in etats.items():
        attrs = s.get("attributes") or {}
        dc, dom = attrs.get("device_class"), eid.split(".")[0]
        if dc == "temperature" and dom == "sensor":
            temps.append({"id": eid, "nom": nom(eid)})
        elif dc == "humidity" and dom == "sensor":
            hums.append({"id": eid, "nom": nom(eid)})
        elif dom in ("light", "switch") and dc not in ("temperature", "humidity"):
            lampes.append({"id": eid, "nom": nom(eid)})
        elif dom == "sensor" and dc == "power":
            puiss.append({"id": eid, "nom": nom(eid)})
        elif dom == "sensor" and dc == "energy":
            energies.append({"id": eid, "nom": nom(eid)})
    toutes = [
        {"id": eid, "nom": nom(eid)}
        for eid, s in etats.items()
        if s.get("state") not in ("unavailable", "unknown")
    ]
    for lst in (temps, hums, lampes, puiss, energies, toutes):
        lst.sort(key=lambda x: x["nom"].lower())
    return {
        "temperatures": temps,
        "humidites": hums,
        "lampes": lampes,
        "puissances": puiss,
        "energies": energies,
        "toutes": toutes[:500],
    }


ROLES_VEHICULE = {
    "batterie": ("niveau de batterie", ("sensor",), ("etat_de_charge", "battery_level", "soc")),
    "autonomie": ("autonomie", ("sensor",), ("autonomie", "range")),
    "statut": ("statut de charge", ("sensor",), ("statut_de_la_recharge", "charging_status")),
    "puissance": ("puissance de charge", ("sensor",), ("puissance_de_charge", "charge_power")),
    "pistolet": ("pistolet branché", ("binary_sensor",), ("pistolet", "plug", "charging_state")),
    "debut": ("début de charge programmée", ("time",), ("debut",)),
    "fin": ("fin de charge programmée", ("time",), ("fin",)),
    "cible": ("objectif de charge", ("number", "sensor"), ("soc_cible", "target_soc")),
    "mode": ("mode de charge", ("select",), ("mode_de_charge",)),
}


EXCLUS_PAR_ROLE = {"batterie": ("cible", "target")}
EXCLUS_VEHICULE = (
    "v2l", "ajoutee", "estimee", "apres", "derniere", "added", "estimated", "after",
    "trip", "journey", "last", "notifications", "fraicheur", "joignabilite",
)


def empreinte_photo(image: str) -> str:
    """Empreinte courte de la photo : sert de version dans l'URL servie."""
    return hashlib.sha1(image.encode("utf-8"), usedforsecurity=False).hexdigest()[:10]


def vehicule_donnees(dec: dict, etats: dict, profil: dict | None = None) -> dict | None:
    """Fiche du véhicule : valeurs découvertes, remplacées par les choix du profil.

    Les mêmes entités servent à la carte Véhicule et à la ligne de « La maison parle ».
    """
    fam = dec.get("familles") or {}
    v = (fam.get("vehicules") or [None])[0]
    opts = (((profil or {}).get("cartes") or {}).get("vehicule") or {}).get("options") or {}
    choix = opts.get("entites") if isinstance(opts.get("entites"), dict) else {}
    if not v and not choix:
        return None

    nom = (v or {}).get("nom") or opts.get("nom") or "Véhicule"
    seuils = opts.get("seuils")
    if not isinstance(seuils, dict):
        seuils = {}
    photo = opts.get("image")
    image = photo if isinstance(photo, str) else ""
    # « Voiture Electrique » -> voiture, electrique : la détection par nom reste collée au véhicule
    jetons = [t for t in "".join(c if c.isalnum() else " " for c in nom.lower()).split() if len(t) >= 2]

    def lisible(eid):
        valeur = _val(etats, eid)
        return valeur not in (None, "", "unavailable", "unknown")

    def auto(role):
        _, domaines, motifs = ROLES_VEHICULE[role]
        exclus = EXCLUS_VEHICULE + EXCLUS_PAR_ROLE.get(role, ())
        trouves = []
        for eid in etats:
            if eid.split(".")[0] not in domaines:
                continue
            e = eid.lower()
            if jetons and not any(t in e for t in jetons):
                continue
            if any(x in e for x in exclus):
                continue
            for rang, motif in enumerate(motifs):
                if motif in e and lisible(eid):
                    trouves.append((rang, len(eid), eid))
                    break
        # d'abord l'ordre des motifs, puis l'identifiant le plus court
        # (« autonomie_electrique » avant « …_v2l »)
        return sorted(trouves)[0][2] if trouves else None

    def auto_schedule(mot):
        for eid in sorted(etats):
            e = eid.lower()
            if e.startswith("time.") and "programm" in e and "charge" in e and mot in e:
                if lisible(eid):
                    return eid
        return None

    def premier(liste):
        return (liste or [None])[0]

    defaut = {
        "batterie": premier((v or {}).get("batteries")),
        "pistolet": premier((v or {}).get("charges")),
        "autonomie": None,
        "statut": premier((v or {}).get("statuts")),
        "debut": auto_schedule("debut"),
        "fin": auto_schedule("fin"),
        "puissance": auto("puissance"),
        "cible": auto("cible"),
        "mode": auto("mode"),
    }
    dists = (v or {}).get("distances") or []
    prefere = [
        e for e in dists
        if ("range" in e or "autonomie" in e)
        and not any(x in e for x in ("added", "estimated", "after", "last", "trip", "journey"))
    ]
    defaut["autonomie"] = premier(prefere or dists)

    entites, valeurs = {}, {}
    for role in ROLES_VEHICULE:
        choisi = choix.get(role)
        eid = choisi or defaut.get(role)
        if eid and not str(eid).startswith(("sensor.", "binary_sensor.", "time.", "number.", "select.")):
            eid = None
        if not choisi and (not eid or not lisible(eid)):
            # entité absente ou disparue (intégration renommée) : détection par nom
            eid = auto(role)
            if not eid and role in ("debut", "fin"):
                eid = auto_schedule("debut" if role == "debut" else "fin")
        entites[role] = eid
        valeurs[role] = _val(etats, eid) if eid else None

    # Type du véhicule : un appareil qui expose une batterie de traction et un
    # état de charge est électrique (ou hybride rechargeable). Un véhicule
    # thermique configuré à la main n'a ni l'un ni l'autre. `options.electrique`
    # permet de forcer le choix si un capteur de batterie 12 V est présent.
    electrique = bool(
        (v or {}).get("batteries")
        or (v or {}).get("charges")
        or valeurs.get("batterie") is not None
        or valeurs.get("pistolet") is not None
    )
    if isinstance(opts.get("electrique"), bool):
        electrique = opts["electrique"]

    return {
        "nom": nom,
        "electrique": electrique,
        "batterie": valeurs["batterie"],
        "autonomie": valeurs["autonomie"],
        "charge": valeurs["pistolet"],
        "pistolet": valeurs["pistolet"],
        "statut": valeurs["statut"],
        "statut_recharge": valeurs["statut"],
        "puissance_charge": valeurs["puissance"],
        "debut_charge": valeurs["debut"],
        "fin_charge": valeurs["fin"],
        "soc_cible": valeurs["cible"],
        "mode_charge": valeurs["mode"],
        "image": "",
        "image_url": (
            "/photo-vehicule?v=" + empreinte_photo(image)
        ) if image else "",
        "seuils": {"faible": seuils.get("faible", 20), "moyen": seuils.get("moyen", 50)},
        "entites": entites,
    }


def payload_etat(complet: bool = True, avec_profil: bool = True) -> dict:
    """Le même JSON pour /api/etat et pour le flux /events.

    `complet=False` laisse de côté ce qui ne bouge pas d'une seconde à l'autre
    (profil et liste d'entités, 80 Ko à eux deux) : le navigateur fusionne avec
    ce qu'il connaît déjà. `avec_profil=False` garde les entités mais omet le
    profil : la découverte de 60 s rafraîchit les menus sans renvoyer la photo
    du véhicule (64 Ko) à chaque écran.
    """
    try:
        p = mod_profil.charger(PROFIL_CHEMIN, creer=False)
    except Exception as exc:  # noqa: BLE001
        print(f"[jwdb] profil illisible, profil vierge servi ({exc})", flush=True)
        p = mod_profil.profil_vierge()
    with VERROU:
        dec = ETAT["decouverte"] or {"cartes": []}
        donnees = ETAT["donnees"] or {}
        brut = ETAT["brut"] or {}
        maj = ETAT["maj"]
        err = ETAT["erreur"]
    pages = p.get("pages") or {}
    # toutes les cartes possibles sont rendues : la palette peut en ajouter une
    # sans attendre un enregistrement pour connaître son contenu
    actives = list(dict.fromkeys(
        [c["id"].split("#")[0] for c in (dec.get("cartes") or [])]
        + [c["id"].split("#")[0] for c in pages.get("dashboard", [])]
        + ["piles", "vehicule"]
    ))
    # conso de l'écran de veille : entité choisie dans le profil, sinon celle de la page Énergie
    ecran_p = p.get("ecran") if isinstance(p.get("ecran"), dict) else {}
    eid_veille = ecran_p.get("conso_entite") if isinstance(ecran_p.get("conso_entite"), str) else ""
    w_veille = (
        _val(_etats(brut), eid_veille) if eid_veille
        else (donnees.get("energie") or {}).get("w")
    )
    corps: dict = {
        "profil": p,
        "cartes": rendre_cartes(donnees, dec, actives),
        "pieces": donnees.get("pieces", []),
        "energie_live": {
            "w": (donnees.get("energie") or {}).get("w"),
            "solaire": (donnees.get("energie") or {}).get("solaire_w"),
        },
        "veille_conso": {"w": w_veille},
        "plan": plan_donnees(p, _etats(brut)),
        "layout": p.get("layout") or mod_profil.LAYOUT_DEFAUT,
        "emplacements": p.get("emplacements") or mod_profil.EMPLACEMENTS_DEFAUT,
        "disponibles": dec.get("cartes", []),
        "entites": listes_entites(brut),
        "piles": donnees.get("piles") or [],
        "vehicule": donnees.get("vehicule") or {},
        "pages": p.get("pages") or {},
        "noms_pages": p.get("noms_pages") or mod_profil.NOMS_PAGES_DEFAUT,
        "cameras": [
            {"id": c.get("entity_id"), "nom": c.get("nom") or c.get("entity_id")}
            for c in cameras_utiles(dec)
        ],
        "calendriers": [
            {"id": c.get("entity_id"), "nom": c.get("nom") or c.get("entity_id")}
            for c in (dec.get("familles") or {}).get("calendriers", [])
        ],
        "maj": maj,
        "erreur": err,
        "ha_url": HA_CFG["url"],
        "version": VERSION,
        "mise_a_jour": dict(MAJ_ETAT),
        "auth": auth_requise(),
        "code_env": bool(code_environ()),
    }
    if not avec_profil:
        # la photo du véhicule vit dans le profil : inutile de la renvoyer
        # à chaque rafraîchissement de découverte
        corps.pop("profil", None)
    if not complet:
        # profil et entités ne changent qu'à la découverte ou à un enregistrement
        corps.pop("profil", None)
        corps.pop("entites", None)
    return corps


DERNIER_PUSH: dict = {"empreinte": ""}


def publier(force: bool = False, complet: bool = False, avec_profil: bool = True) -> None:
    """Construit l'état une fois et le pousse à tous les écrans abonnés.

    Un état identique au précédent n'est pas renvoyé : sans cela, un capteur qui
    bruit (puissance solaire) faisait partir 120 Ko plusieurs fois par seconde
    vers chaque écran, et l'onglet finissait par manquer de mémoire.
    """
    try:
        corps = json.dumps(payload_etat(complet, avec_profil), ensure_ascii=False)
    except Exception as exc:  # noqa: BLE001 - un profil cassé ne doit pas figer le flux
        print(f"[jwdb] état indisponible ({type(exc).__name__}: {exc})", flush=True)
        return
    if complet:
        DERNIER_PUSH["empreinte"] = ""      # la poussée allégée suivante repartira
    else:
        empreinte = hashlib.sha1(corps.encode("utf-8"), usedforsecurity=False).hexdigest()
        if not force and empreinte == DERNIER_PUSH["empreinte"]:
            return
        DERNIER_PUSH["empreinte"] = empreinte
    with VERROU:
        abonnes = list(ABONNES)
    for q in abonnes:
        try:
            q.put_nowait(corps)
        except queue.Full:
            pass  # un écran en retard saute une mise à jour, la suivante arrive


# Un panneau mural n'a pas besoin de 5 images par seconde : Home Assistant
# signale un changement par-ci par-là, on regroupe et on ne redessine que toutes
# les deux secondes.
RAFRAICHISSEMENT = 2.0

AGENDA_CACHE: dict = {"ts": 0.0, "evenements": [], "choix": ()}
ECOLE_CACHE: dict = {"ts": 0.0, "evenements": [], "choix": ()}


def _entite_conso(dec: dict, profil: dict | None = None) -> str:
    """Capteur de consommation choisi dans le profil, sinon détecté.

    On réutilise exactement la sélection de la page Énergie : la courbe du
    dashboard ne doit pas partir sur un autre capteur (dual_metter_power_a =
    solaire, par exemple).
    """
    return _entites_energie(dec, profil).get("conso", "")


def _recalculer(brut: dict, url: str, token: str, avec_agenda: bool = False) -> None:
    definir_fuseau((brut.get("meta") or {}).get("time_zone"))
    dec = decouvrir.analyser(
        brut["meta"],
        brut["areas"],
        brut["devices"],
        brut["entities"],
        brut["states"],
        url=url,
        floors=brut.get("floors"),
    )
    try:
        profil = mod_profil.charger(PROFIL_CHEMIN, creer=False)
    except Exception:
        profil = mod_profil.profil_vierge()
    # Pronote vu et aucun enfant réglé : on les crée une fois (ambre par défaut)
    profil = enfants_depuis_pronote(dec, profil)
    # Nouvelle caméra dans Home Assistant : carte posée seule sur la page Caméras
    profil = cameras_depuis_decouverte(dec, profil)
    choix = tuple(choix_calendriers(profil) or [])
    if (avec_agenda or time.time() - AGENDA_CACHE["ts"] > 300
            or AGENDA_CACHE.get("choix") != choix):
        agenda = None  # construire_donnees ira chercher les calendriers
    else:
        agenda = AGENDA_CACHE["evenements"]
    ecole_choix = tuple(c["entity_id"] for c in calendriers_ecole(dec, profil))
    if (time.time() - ECOLE_CACHE["ts"] > 300
            or ECOLE_CACHE.get("choix") != ecole_choix):
        ecole = None
    else:
        ecole = ECOLE_CACHE["evenements"]
    if avec_agenda and time.time() - ENERGIE_CACHE["ts"] > 60:
        cellules = _entites_energie(dec, profil)
        if cellules["conso"]:
            rafraichir_energie(url, token, cellules["conso"], cellules["solaire"])
    donnees = construire_donnees(brut, dec, url, token, agenda=agenda, profil=profil, ecole=ecole)
    with VERROU:
        ETAT.update(brut=brut, decouverte=dec, donnees=donnees, maj=time.time(), erreur=None)


async def _appel(ws, message: dict, mid: int, drapeau: dict):
    """Appel WS qui laisse passer les événements (sans les perdre)."""
    await ws.send(json.dumps({**message, "id": mid}))
    while True:
        data = json.loads(await asyncio.wait_for(ws.recv(), timeout=25))
        if data.get("type") == "event":
            drapeau["sale"] = True
            continue
        if data.get("id") != mid:
            continue
        if not data.get("success"):
            err = data.get("error") or {}
            raise RuntimeError(err.get("message") or "erreur Home Assistant")
        return data.get("result")


def _maj_etat_local(etats: list, entite: str, nouveau: dict | None) -> bool:
    """Applique un `state_changed` à la liste `get_states` sans rappeler HA."""
    for i, etat in enumerate(etats):
        if etat.get("entity_id") == entite:
            if nouveau is None:
                etats.pop(i)
            else:
                etats[i] = nouveau
            return True
    if nouveau is not None:
        etats.append(nouveau)
    return False


async def _lire_floors(ws, mid: int, drapeau: dict) -> list:
    """Registre des étages, vide si le Home Assistant est trop ancien."""
    try:
        return await _appel(ws, {"type": "config/floor_registry/list"}, mid, drapeau) or []
    except Exception:  # noqa: BLE001 - un HA sans étages ne doit pas bloquer
        return []


async def _session(url: str, token: str) -> None:
    """Une seule connexion WS, abonnée aux changements d'état.

    Chaque `state_changed` met à jour l'état local et déclenche une poussée SSE
    au plus toutes les 2 s (RAFRAICHISSEMENT). Les registres et les calendriers
    sont relus toutes les 60 s : ils ne produisent aucun événement.
    """
    ws_url = (
        url.replace("https://", "wss://").replace("http://", "ws://").rstrip("/")
        + "/api/websocket"
    )
    mid = 0

    def suivant() -> int:
        nonlocal mid
        mid += 1
        return mid

    while not SESSION["stop"].is_set():
        try:
            async with websockets.connect(ws_url, max_size=2**24, open_timeout=10) as ws:
                SESSION["ws"] = ws
                SESSION["loop"] = asyncio.get_running_loop()
                hello = json.loads(await ws.recv())
                if hello.get("type") != "auth_required":
                    raise RuntimeError(f"réponse inattendue : {hello.get('type')}")
                await ws.send(json.dumps({"type": "auth", "access_token": token}))
                rep = json.loads(await ws.recv())
                if rep.get("type") != "auth_ok":
                    raise RuntimeError("jeton refusé")

                drapeau = {"sale": False, "complet": False}
                brut = {
                    "meta": await _appel(ws, {"type": "get_config"}, suivant(), drapeau),
                    "areas": await _appel(ws, {"type": "config/area_registry/list"}, suivant(), drapeau),
                    "devices": await _appel(ws, {"type": "config/device_registry/list"}, suivant(), drapeau),
                    "entities": await _appel(ws, {"type": "config/entity_registry/list"}, suivant(), drapeau),
                    "states": await _appel(ws, {"type": "get_states"}, suivant(), drapeau),
                    "floors": await _lire_floors(ws, suivant(), drapeau),
                }
                await asyncio.to_thread(_recalculer, brut, url, token, True)
                publier()
                await _appel(
                    ws, {"type": "subscribe_events", "event_type": "state_changed"}, suivant(), drapeau
                )

                dernier = time.monotonic()
                complet = dernier
                while not SESSION["stop"].is_set():
                    try:
                        msg = json.loads(await asyncio.wait_for(ws.recv(), timeout=0.2))
                        if msg.get("type") == "event":
                            drapeau["sale"] = True
                            ev = (msg.get("event") or {}).get("data") or {}
                            eid = ev.get("entity_id")
                            if eid:
                                _maj_etat_local(brut["states"], eid, ev.get("new_state"))
                            else:
                                drapeau["complet"] = True
                    except asyncio.TimeoutError:
                        pass
                    t = time.monotonic()
                    # La découverte complète passe d'abord : sinon, sur un HA qui
                    # change d'état au moins toutes les 2 s, la branche « sale »
                    # était toujours vraie et le rafraîchissement des registres
                    # n'arrivait jamais. Le profil n'est pas renvoyé (photo) :
                    # les menus reçoivent « entites » et « disponibles ».
                    if t - complet >= 60:
                        brut = {
                            "meta": brut["meta"],
                            "areas": await _appel(ws, {"type": "config/area_registry/list"}, suivant(), drapeau),
                            "devices": await _appel(ws, {"type": "config/device_registry/list"}, suivant(), drapeau),
                            "entities": await _appel(ws, {"type": "config/entity_registry/list"}, suivant(), drapeau),
                            "states": await _appel(ws, {"type": "get_states"}, suivant(), drapeau),
                            "floors": await _lire_floors(ws, suivant(), drapeau),
                        }
                        await asyncio.to_thread(_recalculer, brut, url, token, True)
                        publier(force=True, complet=True, avec_profil=False)
                        dernier = complet = t
                        drapeau["sale"] = False
                        drapeau["complet"] = False
                    elif drapeau["sale"] and t - dernier >= RAFRAICHISSEMENT:
                        if drapeau["complet"]:
                            brut["states"] = await _appel(ws, {"type": "get_states"}, suivant(), drapeau)
                            drapeau["complet"] = False
                        await asyncio.to_thread(
                            _recalculer, {**brut, "states": list(brut["states"])}, url, token, False
                        )
                        publier()
                        dernier = t
                        drapeau["sale"] = False
        except Exception as exc:  # noqa: BLE001 - le serveur survit à une coupure de HA
            SESSION["ws"] = None
            SESSION["loop"] = None
            with VERROU:
                ETAT["erreur"] = f"{type(exc).__name__}: {exc}"
            publier()
            for _ in range(30):
                if SESSION["stop"].is_set():
                    return
                await asyncio.sleep(0.1)


def slug_piece(nom: str) -> str:
    n = unicodedata.normalize("NFKD", nom.lower())
    n = "".join(c for c in n if not unicodedata.combining(c))
    out = []
    for ch in n:
        if ch.isalnum():
            out.append(ch)
        elif out and out[-1] != "_":
            out.append("_")
    return "".join(out).strip("_") or "piece"


def _plan_pieces(areas: list[dict], par_piece: dict) -> list[dict]:
    """Dispose une liste de pièces en grille sur le canevas 1600 × 900."""
    cols = 3 if len(areas) > 4 else 2
    lignes = (len(areas) + cols - 1) // cols
    marge, gouttiere = 30, 24
    w = (1600 - 2 * marge - (cols - 1) * gouttiere) / cols
    h = (900 - 2 * marge - (lignes - 1) * gouttiere) / lignes

    pieces = []
    cles: set[str] = set()
    for i, a in enumerate(areas):
        c, r = i % cols, i // cols
        base = slug_piece(a["nom"])
        cle = base
        n = 2
        while cle in cles:          # deux pièces peuvent slugifier pareil
            cle = f"{base}_{n}"
            n += 1
        cles.add(cle)
        infos = par_piece.get(a.get("id") or a["nom"], {})
        lampes = infos.get("lampes", [])
        positions = [
            [round(w / 2 + (j - (len(lampes) - 1) / 2) * 70), round(h - 40)]
            for j in range(len(lampes))
        ]
        pieces.append(
            {
                "cle": cle,
                "nom": a["nom"],
                "temperature": infos.get("temperature", ""),
                "humidite": infos.get("humidite", ""),
                "lampes": lampes,
                "lampes_pos": positions,
                "x": round(marge + c * (w + gouttiere)),
                "y": round(marge + r * (h + gouttiere)),
                "w": round(w),
                "h": round(h),
            }
        )
    return pieces


def plan_depuis_decouverte(dec: dict) -> dict | None:
    """Grille de pièces depuis les areas, étage par étage quand HA les déclare.

    C'est le point de départ d'un nouvel utilisateur : il ajuste ensuite les
    tailles et les positions dans l'éditeur. Les pièces sans capteur sont
    conservées : le registre des areas suffit. None si aucune pièce déclarée.
    """
    areas = dec.get("pieces") or []
    if not areas:
        return None
    fam = dec.get("familles") or {}
    par_piece: dict[str, dict] = {}
    for f in fam.get("temperatures", []):
        if f.get("piece") and not f.get("systeme"):
            par_piece.setdefault(f.get("piece_id") or f["piece"], {})["temperature"] = f["entity_id"]
    for f in fam.get("humidite", []):
        if f.get("piece"):
            par_piece.setdefault(f.get("piece_id") or f["piece"], {})["humidite"] = f["entity_id"]
    for f in fam.get("lampes", []):
        if f.get("piece"):
            par_piece.setdefault(f.get("piece_id") or f["piece"], {}).setdefault("lampes", []).append(f["entity_id"])

    groupes: list[dict] = []
    etages = [e for e in (dec.get("etages") or []) if isinstance(e, dict) and e.get("id")]
    if etages:
        par_etage: dict[str, list[dict]] = {}
        sans_etage: list[dict] = []
        rdc_id = next((e["id"] for e in etages if e.get("niveau") == 0), None)
        for a in areas:
            # Une area sans étage rejoint le RDC quand il existe, plutôt que de
            # créer un niveau « Sans étage » qui surprendrait l'utilisateur.
            fid = a.get("floor_id") or rdc_id
            if fid:
                par_etage.setdefault(fid, []).append(a)
            else:
                sans_etage.append(a)
        etages.sort(key=lambda e: (
            e.get("niveau") is None,
            e.get("niveau") if e.get("niveau") is not None else 0,
            str(e.get("nom") or e["id"]).lower(),
        ))
        for e in etages:
            groupe_areas = par_etage.pop(e["id"], [])
            if groupe_areas:
                groupes.append({
                    "id": e["id"],
                    "nom": e.get("nom") or e["id"],
                    "niveau": e.get("niveau"),
                    "pieces": _plan_pieces(groupe_areas, par_piece),
                })
        # Une area peut référencer un étage absent du registre (HA ancien).
        for fid, groupe_areas in par_etage.items():
            groupes.append({
                "id": fid,
                "nom": next((a.get("etage") for a in groupe_areas if a.get("etage")), fid),
                "niveau": None,
                "pieces": _plan_pieces(groupe_areas, par_piece),
            })
        if sans_etage:
            groupes.append({
                "id": "sans_etage",
                "nom": "Sans étage",
                "niveau": None,
                "pieces": _plan_pieces(sans_etage, par_piece),
            })

    if not groupes:
        return {
            "grille": 10,
            "texte": 1.0,
            "pieces": _plan_pieces(areas, par_piece),
        }
    if len(groupes) == 1:
        return {
            "grille": 10,
            "texte": 1.0,
            "pieces": groupes[0]["pieces"],
        }
    actif = next((g for g in groupes if g.get("niveau") == 0), groupes[0])
    return {
        "grille": 10,
        "texte": 1.0,
        "pieces": actif["pieces"],
        "etages": [
            {"id": g["id"], "nom": g["nom"], "niveau": g.get("niveau"), "pieces": g["pieces"]}
            for g in groupes
        ],
        "actif": actif["id"],
    }


def generer_plan() -> tuple[int, dict]:
    """Remplace le plan du profil par une grille construite depuis les areas."""
    try:
        p = mod_profil.charger(PROFIL_CHEMIN, creer=False)
    except Exception:
        return 500, {"ok": False, "erreur": "profil illisible"}
    with VERROU:
        dec = ETAT["decouverte"] or {}
    plan = plan_depuis_decouverte(dec)
    if plan is None:
        return 400, {"ok": False, "erreur": "aucune pièce déclarée dans Home Assistant"}
    plan["grille"] = p.get("plan", {}).get("grille", 10)
    plan["texte"] = p.get("plan", {}).get("texte", 1.0)
    p["plan"] = plan
    mod_profil.enregistrer(PROFIL_CHEMIN, p)
    publier()
    etages = len(plan.get("etages") or [])
    pieces = (
        sum(len(e.get("pieces") or []) for e in plan["etages"])
        if etages else len(plan.get("pieces") or [])
    )
    return 200, {"ok": True, "pieces": pieces, "etages": etages}


def commander_lampe(entite: str, corps: dict | None = None) -> tuple[int, dict]:
    """La SEULE écriture vers Home Assistant, comme sur le panneau mural.

    Sans réglage : bascule (toggle). Avec `luminosite` (%), `couleur` (rgb) ou
    `kelvin`, allume la lampe avec ces réglages ; `on: false` l'éteint.

    Garde-fou : l'entité doit figurer dans les lampes du plan et être d'un
    domaine autorisé. Le panneau ne peut pas appeler un service arbitraire.
    """
    corps = corps if isinstance(corps, dict) else {}
    try:
        p = mod_profil.charger(PROFIL_CHEMIN, creer=False)
    except Exception:
        return 500, {"ok": False, "erreur": "profil illisible"}
    # Autorisées : les lampes du plan ET les lampes/prises détectées par la
    # découverte (cartes Lampes et Prises : un bouton par appareil).
    autorisees = set(entites_lampes_plan(p.get("plan") or {}))
    familles = (ETAT.get("decouverte") or {}).get("familles") or {}
    for famille in ("lampes", "prises"):
        autorisees.update(
            f.get("entity_id") for f in (familles.get(famille) or []) if f.get("entity_id")
        )
    if entite not in autorisees:
        return 400, {"ok": False, "erreur": "entité absente des lampes et prises détectées"}
    domaine = entite.split(".", 1)[0]
    if domaine not in ("light", "switch"):
        return 400, {"ok": False, "erreur": "domaine non autorisé"}

    donnees: dict = {"entity_id": entite}
    reglage = any(corps.get(k) is not None for k in ("luminosite", "couleur", "kelvin"))
    if corps.get("on") is False:
        service = "turn_off"
    elif reglage:
        service = "turn_on"
        if domaine == "light":
            if corps.get("luminosite") is not None:
                donnees["brightness_pct"] = max(1, min(100, int(corps["luminosite"])))
            if corps.get("kelvin") is not None:
                donnees["color_temp_kelvin"] = max(1000, min(10000, int(corps["kelvin"])))
            couleur = corps.get("couleur")
            if isinstance(couleur, (list, tuple)) and len(couleur) == 3:
                donnees["rgb_color"] = [max(0, min(255, int(v))) for v in couleur]
    elif corps.get("on") is True:
        service = "turn_on"
    else:
        service = "toggle"

    req = urllib.request.Request(
        f"{HA_CFG['url'].rstrip('/')}/api/services/{domaine}/{service}",
        data=json.dumps(donnees).encode(),
        method="POST",
        headers={
            "Authorization": f"Bearer {HA_CFG['token']}",
            "Content-Type": "application/json",
        },
    )
    try:
        with _ouvrir(req, timeout=8) as r:
            r.read()
    except Exception as exc:  # noqa: BLE001
        return 502, {"ok": False, "erreur": f"{type(exc).__name__}: {exc}"}
    return 200, {"ok": True}


def _message_connexion(exc: Exception) -> str:
    """Traduit une erreur technique en phrase utile pour un non-informaticien."""
    txt = f"{type(exc).__name__}: {exc}".lower()
    if "auth_invalid" in txt or "jeton refusé" in txt or "401" in txt:
        return "Jeton refusé. Recrée un jeton d'accès longue durée dans Home Assistant."
    if (
        "name or service not known" in txt
        or "nodename nor servname" in txt
        or "gaierror" in txt
        or "getaddrinfo" in txt
    ):
        return (
            "Adresse introuvable. Essaie l'adresse IP de Home Assistant "
            "(exemple : http://192.168.1.10:8123)."
        )
    if "connection refused" in txt or "errno 111" in txt or "connect call failed" in txt:
        return "Rien ne répond à cette adresse. Vérifie l'IP et que Home Assistant est allumé."
    if "timed out" in txt or "timeout" in txt:
        return "Home Assistant met trop de temps à répondre. Vérifie le réseau."
    if "certificate" in txt or "ssl" in txt or "tls" in txt:
        return "Certificat non reconnu. Utilise http:// sur le réseau local."
    if (
        "did not receive a valid http response" in txt
        or "invalidstatus" in txt
        or "404" in txt
        or "403" in txt
    ):
        return (
            "Cette adresse répond, mais ce n'est pas Home Assistant. "
            "Vérifie le port (8123 en général)."
        )
    return "Connexion impossible. Vérifie l'adresse, le port et le jeton."


BASE_DIR = pathlib.Path(__file__).resolve().parent
DEPOT_GITHUB = "JWFr11/JWDB"
MAJ_CACHE: dict = {"ts_version": 0.0, "version": "", "ts_commit": 0.0, "commit": ""}
# état de la surveillance, poussé à chaque écran (petit : quelques dizaines d'octets)
MAJ_ETAT: dict = {"disponible": False, "commit": "", "commit_distant": "", "derniere": ""}


def _en_docker() -> bool:
    return pathlib.Path("/.dockerenv").exists()


def derniere_version() -> str:
    """Dernière étiquette publiée sur GitHub, vide si le réseau ne répond pas.

    Résultat gardé 10 minutes : l'API publique limite les appels par adresse.
    """
    if time.time() - MAJ_CACHE["ts_version"] < 600:
        return MAJ_CACHE["version"]
    req = urllib.request.Request(
        f"https://api.github.com/repos/{DEPOT_GITHUB}/tags?per_page=5",
        headers={"User-Agent": "JWDB", "Accept": "application/vnd.github+json"},
    )
    version = ""
    try:
        with _ouvrir(req, timeout=8) as reponse:
            for tag in json.load(reponse) or []:
                if tag.get("name"):
                    version = str(tag["name"]).lstrip("v")
                    break
    except Exception as exc:  # noqa: BLE001
        print(f"[jwdb] version distante illisible ({exc})", flush=True)
    MAJ_CACHE.update(ts_version=time.time(), version=version)
    return version


def _commit_local() -> str:
    """Commit installé : lu dans Git, ou écrit par install.sh dans data/commit."""
    if _en_docker():
        marque = pathlib.Path("/data/commit")
        try:
            return marque.read_text(encoding="utf-8").strip()[:7]
        except OSError:
            return ""
    try:
        r = subprocess.run(
            ["git", "-C", str(BASE_DIR), "rev-parse", "--short", "HEAD"],
            capture_output=True, text=True, timeout=10,
        )
    except (OSError, subprocess.SubprocessError):
        return ""
    return r.stdout.strip()[:7] if r.returncode == 0 else ""


def _commit_distant() -> str:
    """Dernier commit de la branche main sur GitHub, vide si le réseau échoue."""
    if time.time() - MAJ_CACHE["ts_commit"] < 600:
        return MAJ_CACHE["commit"]
    # Avec Git sous la main, `ls-remote` est immédiat et exact ; l'API GitHub
    # peut renvoyer le commit précédent quelques secondes après une poussée.
    if not _en_docker() and (BASE_DIR / ".git").exists():
        try:
            r = subprocess.run(
                ["git", "-C", str(BASE_DIR), "ls-remote", "origin", "refs/heads/main"],
                capture_output=True, text=True, timeout=20,
            )
            if r.returncode == 0 and r.stdout.strip():
                commit = r.stdout.split()[0][:7]
                MAJ_CACHE.update(ts_commit=time.time(), commit=commit)
                return commit
        except (OSError, subprocess.SubprocessError):
            pass
    req = urllib.request.Request(
        f"https://api.github.com/repos/{DEPOT_GITHUB}/commits/main",
        headers={"User-Agent": "JWDB", "Accept": "application/vnd.github+json"},
    )
    commit = ""
    try:
        with _ouvrir(req, timeout=8) as reponse:
            commit = str((json.load(reponse) or {}).get("sha") or "")[:7]
    except Exception as exc:  # noqa: BLE001
        print(f"[jwdb] commit distant illisible ({exc})", flush=True)
    MAJ_CACHE.update(ts_commit=time.time(), commit=commit)
    return commit


def _annonce_chemin() -> pathlib.Path:
    """Fichier de la dernière annonce de mise à jour, à côté du profil."""
    return pathlib.Path(PROFIL_CHEMIN).parent / "maj-annonce.json"


def _message_commit(message: str) -> dict:
    """Sujet et corps d'un message de commit : l'annonce montre le corps
    (les points listés d'une version groupée, par exemple), pas seulement
    la première ligne « JWDB 1.x-beta »."""
    lignes = message.replace("\r\n", "\n").strip().splitlines()
    sujet = lignes[0].strip() if lignes else ""
    corps = "\n".join(lignes[1:]).strip()
    return {"sujet": sujet, **({"corps": corps} if corps else {})}


def _lire_commits_git(sortie: str) -> list[dict]:
    """Décode `%h%x1f%s%x1f%ad%x1f%b%x1e` (un enregistrement par commit)."""
    entrees = []
    for bloc in sortie.split("\x1e"):
        parts = bloc.split("\x1f")
        if len(parts) < 3:
            continue
        entree = {"sha": parts[0].strip(), "sujet": parts[1].strip(),
                  "date": parts[2].strip()}
        corps = parts[3].strip() if len(parts) > 3 else ""
        if corps:
            entree["corps"] = corps
        entrees.append(entree)
    return entrees


def _commits_entre(avant: str, apres: str) -> list[dict]:
    """Sujets des commits entre deux versions, par Git ou par l'API GitHub."""
    if not (avant and apres) or avant == apres:
        return []
    if not _en_docker() and (BASE_DIR / ".git").exists():
        try:
            r = subprocess.run(
                ["git", "-C", str(BASE_DIR), "log", f"{avant}..{apres}",
                 "--pretty=format:%h%x1f%s%x1f%ad%x1f%b%x1e", "--date=short"],
                capture_output=True, text=True, timeout=20,
            )
            if r.returncode == 0:
                entrees = _lire_commits_git(r.stdout)
                if entrees:
                    return entrees
        except (OSError, subprocess.SubprocessError):
            pass
    req = urllib.request.Request(
        f"https://api.github.com/repos/{DEPOT_GITHUB}/compare/{avant}...{apres}",
        headers={"User-Agent": "JWDB", "Accept": "application/vnd.github+json"},
    )
    try:
        with _ouvrir(req, timeout=10) as reponse:
            data = json.load(reponse) or {}
    except Exception as exc:  # noqa: BLE001
        print(f"[jwdb] comparaison distante illisible ({exc})", flush=True)
        return []
    entrees = []
    for c in data.get("commits") or []:
        commit = c.get("commit") or {}
        entree = {
            "sha": str(c.get("sha") or "")[:7],
            "date": str((commit.get("author") or {}).get("date") or "")[:10],
        }
        entree.update(_message_commit(str(commit.get("message") or "")))
        entrees.append(entree)
    return entrees


def _derniers_commits(n: int = 6) -> list[dict]:
    """Derniers commits du dépôt, installés ou non."""
    if not _en_docker() and (BASE_DIR / ".git").exists():
        try:
            r = subprocess.run(
                ["git", "-C", str(BASE_DIR), "log", f"-{n}",
                 "--pretty=format:%h%x1f%s%x1f%ad%x1f%b%x1e", "--date=short"],
                capture_output=True, text=True, timeout=15,
            )
            if r.returncode == 0:
                return _lire_commits_git(r.stdout)
        except (OSError, subprocess.SubprocessError):
            pass
    return []


def lire_annonce() -> dict:
    """Annonce écrite par la dernière mise à jour, avec son état « déjà vue »."""
    try:
        data = json.loads(_annonce_chemin().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"present": False}
    if not isinstance(data, dict):
        return {"present": False}
    return {"present": True, **data}


def marquer_annonce_vue() -> tuple[int, dict]:
    data = lire_annonce()
    if not data.get("present"):
        return 200, {"ok": True}
    data.pop("present", None)
    data["vu"] = True
    try:
        _annonce_chemin().write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    except OSError as exc:  # noqa: BLE001
        return 500, {"ok": False, "erreur": str(exc)}
    return 200, {"ok": True}


def surveiller_maj(intervalle: int = 30 * 60) -> None:
    """Vérifie en tâche de fond si une version plus récente existe.

    Sans cela, un utilisateur ne voit la mise à jour que s'il ouvre les
    réglages : le panneau affiche une pastille sur la roue dès qu'il y a du neuf.
    """
    while True:
        try:
            MAJ_CACHE.update(ts_version=0.0, ts_commit=0.0)   # lecture fraîche
            local, distant = _commit_local(), _commit_distant()
            MAJ_ETAT.update(
                disponible=bool(local and distant and local != distant),
                commit=local,
                commit_distant=distant,
                derniere=derniere_version(),
            )
            publier()
        except Exception as exc:  # noqa: BLE001 - jamais bloquant
            print(f"[jwdb] vérification de version impossible ({exc})", flush=True)
        time.sleep(max(600, intervalle))


def suivre_commit() -> None:
    """Au démarrage : si le commit a changé, écrit l'annonce des changements.

    Couvre les mises à jour faites par le bouton, par `install.sh` ou à la main :
    le panneau compare le commit qu'il fait tourner à celui du démarrage
    précédent, et prépare la liste des commits intermédiaires.
    """
    actuel = _commit_local()
    if not actuel:
        return
    marque = pathlib.Path(PROFIL_CHEMIN).parent / "maj-commit.json"
    avant = ""
    try:
        avant = str(json.loads(marque.read_text(encoding="utf-8")).get("commit") or "")
    except (OSError, ValueError):
        avant = ""
    if avant and avant != actuel:
        annonce = {
            "avant": avant,
            "apres": actuel,
            "date": time.strftime("%Y-%m-%d %H:%M"),
            "commits": _commits_entre(avant, actuel),
            "vu": False,
        }
        try:
            _annonce_chemin().write_text(
                json.dumps(annonce, ensure_ascii=False), encoding="utf-8")
            print(f"[jwdb] mise à jour détectée : {avant} -> {actuel}", flush=True)
        except OSError as exc:  # noqa: BLE001
            print(f"[jwdb] annonce non écrite ({exc})", flush=True)
    try:
        marque.write_text(json.dumps({"commit": actuel}), encoding="utf-8")
    except OSError as exc:  # noqa: BLE001
        print(f"[jwdb] suivi de version non écrit ({exc})", flush=True)


def etat_maj(frais: bool = False) -> dict:
    """Ce que le panneau peut faire : se mettre à jour seul, ou donner la commande.

    `frais=True` ignore le cache de 10 minutes : le tiroir des réglages le
    demande, pour ne pas annoncer « à jour » sur un commit périmé.
    """
    if frais:
        MAJ_CACHE.update(ts_version=0.0, ts_commit=0.0)
    docker = _en_docker()
    commit, distant = _commit_local(), _commit_distant()
    # Le numéro de version ne bouge pas à chaque commit : c'est le commit qui
    # dit si l'installation est à jour. Sans commit connu des deux côtés, on
    # retombe sur la comparaison des versions.
    a_jour = (commit == distant) if (commit and distant) else (VERSION == derniere_version())
    # La vérification met à jour l'état partagé : la pastille de la roue suit
    # immédiatement, sans attendre le contrôle de fond suivant.
    MAJ_ETAT.update(
        disponible=not a_jour, commit=commit, commit_distant=distant, derniere=derniere_version()
    )
    if frais:
        publier()
    return {
        "version": VERSION,
        "commit": commit,
        "commit_distant": distant,
        "a_jour": a_jour,
        "derniere": derniere_version(),
        "mode": "docker" if docker else "source",
        # en conteneur, install.sh pose ce marqueur quand le service de l'hôte
        # surveille bien les demandes de mise à jour
        # en conteneur, le panneau met à jour son code dans /data/app : plus
        # besoin d'un service côté hôte pour que le bouton fonctionne
        "automatique": True if docker else (BASE_DIR / ".git").exists(),
        "commande": ("bash /opt/jwdb/install.sh" if docker
                     else "git pull && sudo systemctl restart panneau (dans le dossier du dépôt)"),
    }


CODE_TARBALL = "https://codeload.github.com/JWFr11/JWDB/tar.gz/{ref}"


def _extraire_archive(tar: tarfile.TarFile, dest: pathlib.Path) -> None:
    """Extrait une archive sans laisser un membre sortir de `dest`.

    `filter="data"` (Python 3.12 et plus) refuse déjà les chemins absolus, les
    « .. » et les liens. Sur un Python plus ancien le paramètre n'existe pas :
    les mêmes contrôles sont refaits à la main plutôt que d'extraire n'importe
    quoi dans /data.
    """
    dest = dest.resolve()
    try:
        tar.extractall(dest, filter="data")
        return
    except TypeError:                            # Python < 3.12
        pass
    membres = []
    for m in tar.getmembers():
        cible = (dest / m.name).resolve()
        if cible != dest and dest not in cible.parents:
            raise ValueError(f"chemin hors de la destination : {m.name}")
        if m.issym() or m.islnk() or m.ischr() or m.isblk() or m.isfifo():
            raise ValueError(f"lien ou périphérique refusé : {m.name}")
        membres.append(m)
    for m in membres:
        tar.extract(m, dest)


def _maj_par_code() -> tuple[int, dict]:
    """Met à jour le code dans /data/app, sans reconstruire l'image.

    Une installation Docker ne peut pas reconstruire sa propre image. Elle peut
    en revanche faire tourner un code plus récent depuis le volume, que
    `docker-entrypoint.sh` prend en priorité : la mise à jour marche donc même
    quand le service de surveillance de l'hôte n'a jamais été installé.
    """
    base = pathlib.Path("/data")
    travail = base / ".maj"
    shutil.rmtree(travail, ignore_errors=True)
    # L'archive est demandée pour le commit annoncé par GitHub (et non pour
    # « main », qui peut bouger entre la vérification et le téléchargement).
    distant = _commit_distant()
    ref = distant or "refs/heads/main"
    try:
        travail.mkdir(parents=True)
        archive = travail / "code.tar.gz"
        with _ouvrir(urllib.request.Request(CODE_TARBALL.format(ref=ref)), timeout=60) as rep:
            with open(archive, "wb") as fichier:
                shutil.copyfileobj(rep, fichier)
        with tarfile.open(archive, "r:gz") as tar:
            _extraire_archive(tar, travail / "src")
        racines = [p for p in (travail / "src").iterdir() if p.is_dir()]
        if not racines:
            return 500, {"ok": False, "erreur": "Archive vide."}
        racine = racines[0]
        if distant and distant[:7] not in racine.name:
            return 500, {
                "ok": False,
                "erreur": "L'archive téléchargée ne correspond pas au commit annoncé.",
            }
        # Si les dépendances changent, l'image doit être reconstruite : le code
        # seul ne suffirait pas et le panneau refuserait de démarrer.
        nouveau = (racine / "requirements.txt").read_text(encoding="utf-8").strip()
        actuel = (BASE_DIR / "requirements.txt").read_text(encoding="utf-8").strip()
        if nouveau != actuel:
            return 400, {
                "ok": False,
                "erreur": "Cette version change les dépendances : lance "
                          "« bash /opt/jwdb/install.sh » pour reconstruire l'image.",
            }
        neuve = base / "app.new"
        shutil.rmtree(neuve, ignore_errors=True)
        shutil.copytree(racine, neuve)
        cible = base / "app"
        ancienne = base / "app.old"
        shutil.rmtree(ancienne, ignore_errors=True)
        if cible.exists():
            cible.rename(ancienne)
        neuve.rename(cible)
        # Date d'installation : docker-entrypoint.sh compare cette date à celle
        # de l'image et prend le code le plus récent. Sans elle, une image
        # reconstruite ensuite restait ignorée au profit de ce dossier.
        (cible / ".build-date").write_text(str(int(time.time())), encoding="utf-8")
        # commit installé, pour que la pastille et l'annonce soient justes
        if distant:
            (base / "commit").write_text(distant, encoding="utf-8")
    except Exception as exc:  # noqa: BLE001
        shutil.rmtree(travail, ignore_errors=True)
        return 500, {"ok": False, "erreur": f"Téléchargement impossible : {exc}"}
    shutil.rmtree(travail, ignore_errors=True)
    threading.Timer(1.5, lambda: os._exit(0)).start()
    return 200, {
        "ok": True,
        "message": "Mise à jour appliquée. Le panneau redémarre dans un instant.",
    }


def lancer_maj() -> tuple[int, dict]:
    """Met à jour : tirage Git puis redémarrage, ou demande au service de l'hôte."""
    if _en_docker():
        # Service de l'hôte présent : il reconstruit l'image, ce qui est le plus
        # propre. Sinon le panneau met à jour son propre code dans /data/app.
        if pathlib.Path("/data/maj-auto").exists():
            marque = pathlib.Path("/data/maj-demande")
            try:
                marque.write_text(str(time.time()), encoding="utf-8")
            except OSError as exc:  # noqa: BLE001
                return 500, {"ok": False, "erreur": f"Demande non écrite : {exc}"}
            return 200, {
                "ok": True,
                "message": "Mise à jour demandée. La reconstruction prend une à deux minutes, "
                           "le panneau revient seul.",
            }
        return _maj_par_code()
    if not (BASE_DIR / ".git").exists():
        return 400, {
            "ok": False,
            "erreur": "Cette installation n'a pas été faite depuis le dépôt Git.",
            "commande": "bash /opt/jwdb/install.sh",
        }
    avant = _commit_local()
    try:
        tirage = subprocess.run(
            ["git", "-C", str(BASE_DIR), "pull", "--ff-only"],
            capture_output=True, text=True, timeout=120,
        )
    except (OSError, subprocess.SubprocessError) as exc:  # noqa: BLE001
        return 500, {"ok": False, "erreur": f"git : {exc}"}
    if tirage.returncode != 0:
        message = (tirage.stderr or tirage.stdout or "").strip().splitlines()
        return 500, {"ok": False, "erreur": "Tirage impossible : " + (message[-1] if message else "erreur git")}
    deja = "Already up to date" in (tirage.stdout or "") or "déjà à jour" in (tirage.stdout or "")
    apres = _commit_local()
    if not deja and apres and apres != avant:
        annonce = {
            "avant": avant,
            "apres": apres,
            "date": time.strftime("%Y-%m-%d %H:%M"),
            "commits": _commits_entre(avant, apres),
            "vu": False,
        }
        try:
            _annonce_chemin().write_text(
                json.dumps(annonce, ensure_ascii=False), encoding="utf-8")
        except OSError as exc:  # noqa: BLE001
            print(f"[jwdb] annonce non écrite ({exc})", flush=True)
    # le service redémarre seul (Restart=always) : on lui rend la main après la réponse
    threading.Timer(1.5, lambda: os._exit(0)).start()
    return 200, {
        "ok": True,
        "message": "Déjà à jour. Redémarrage." if deja else "Mise à jour appliquée. Redémarrage.",
    }


def changer_jeton(token: str) -> tuple[int, dict]:
    """Change le jeton Home Assistant depuis les réglages, sans changer d'adresse.

    Le jeton est d'abord essayé sur Home Assistant : un jeton refusé laisserait
    le panneau muet jusqu'au prochain redémarrage, sans explication.
    """
    token = (token or "").strip()
    if not token:
        return 400, {"ok": False, "erreur": "Colle le nouveau jeton d'accès longue durée."}
    if not HA_CFG["url"]:
        return 400, {"ok": False, "erreur": "Aucun Home Assistant enregistré."}
    try:
        asyncio.run(decouvrir.interroger(HA_CFG["url"], token))
    except Exception as exc:  # noqa: BLE001
        return 400, {"ok": False, "erreur": _message_connexion(exc)}
    try:
        ecrire_config(CONFIG_CHEMIN, HA_CFG["url"], token)
    except OSError as exc:  # noqa: BLE001
        return 500, {"ok": False, "erreur": f"Enregistrement impossible : {exc}"}
    if TOKEN_CHEMIN is not None and TOKEN_CHEMIN.exists():
        try:
            ecrire_token(TOKEN_CHEMIN, token)
        except OSError as exc:  # noqa: BLE001
            print(f"[jwdb] fichier jeton non mis à jour ({exc})", flush=True)
    HA_CFG["token"] = token
    arreter_session()
    demarrer_session(HA_CFG["url"], token)
    print("[jwdb] jeton Home Assistant remplacé depuis les réglages", flush=True)
    return 200, {"ok": True}


def configurer(url: str, token: str, code: str | None = None,
               forcer: bool = False) -> tuple[int, dict]:
    """Assistant de premier démarrage : teste, enregistre, démarre.

    Le jeton est écrit dans config.json en 600. Il n'apparaît jamais dans une
    réponse ni dans un journal. `forcer=True` permet de changer de Home
    Assistant sans redémarrer l'application.
    """
    global CODE_HASH
    url = (url or "").strip().rstrip("/")
    token = (token or "").strip()
    if not url_valide(url):
        return 400, {
            "ok": False,
            "erreur": "Adresse invalide. Exemple : http://192.168.1.10:8123",
        }
    if _hote_interdit(url):
        return 400, {
            "ok": False,
            "erreur": "Adresse non autorisée : les adresses de métadonnées ne sont pas acceptées.",
        }
    if not token and forcer and HA_CFG["token"]:
        # Ne jamais envoyer le jeton existant à une autre origine : c'est le
        # vecteur qui permettait de le récupérer en changeant simplement l'URL.
        if not _meme_origine(url, HA_CFG["url"]):
            return 400, {
                "ok": False,
                "erreur": "Nouvelle adresse : ressaisis le jeton d'accès pour confirmer.",
            }
        token = HA_CFG["token"]          # même HA : garder le jeton existant
    if not token:
        return 400, {"ok": False, "erreur": "Jeton manquant. Colle le jeton d'accès longue durée."}
    if code_environ():
        code = None                      # le code vient de l'environnement
    # Le panneau commande la maison : sur une installation neuve, le code n'est
    # pas facultatif. Sans lui, toute personne du réseau ouvre le panneau et
    # dispose du jeton Home Assistant enregistré juste à côté.
    if not CODE_HASH and not code_environ():
        if not (code or "").strip():
            return 400, {
                "ok": False,
                "erreur": "Choisis un code d'accès (4 caractères minimum) : "
                          "sans lui, n'importe qui sur le réseau ouvre le panneau.",
            }
    if code:
        if not acces.code_acceptable(code):
            return 400, {
                "ok": False,
                "erreur": "Le code d'accès doit faire au moins 4 caractères, sans espace.",
            }
    if (
        SESSION["thread"] is not None
        and SESSION["thread"].is_alive()
        and not forcer
        and (url != HA_CFG["url"] or token != HA_CFG["token"])
    ):
        return 409, {
            "ok": False,
            "erreur": "Déjà connecté. Utilise « Changer de Home Assistant » pour te reconnecter.",
        }
    try:
        brut = asyncio.run(decouvrir.interroger(url, token))
    except Exception as exc:  # noqa: BLE001
        return 400, {"ok": False, "erreur": _message_connexion(exc)}
    dec = decouvrir.analyser(
        brut["meta"], brut["areas"], brut["devices"], brut["entities"], brut["states"],
        url=url, floors=brut.get("floors"),
    )
    fuseau = str((brut.get("meta") or {}).get("time_zone") or "")
    definir_fuseau(fuseau)
    if code is not None:
        CODE_HASH = acces.hacher(code)
    if forcer:
        arreter_session()
    ecrire_config(
        CONFIG_CHEMIN, url, token,
        code_hash=(CODE_HASH if code is not None else None),
        fuseau=fuseau,
    )
    # Le service peut démarrer avec --token-file : sans cette mise à jour, le
    # fichier reprenait la main au prochain redémarrage et le nouveau jeton
    # semblait ignoré.
    if TOKEN_CHEMIN is not None and TOKEN_CHEMIN.exists():
        try:
            ecrire_token(TOKEN_CHEMIN, token)
        except OSError as exc:  # noqa: BLE001 - config.json reste la source de secours
            print(f"[jwdb] fichier jeton non mis à jour ({exc})", flush=True)
    HA_CFG["url"] = url
    HA_CFG["token"] = token
    PRET["ok"] = True
    if not PROFIL_CHEMIN.exists():
        profil = mod_profil.depuis_decouverte(dec, url)
        plan = plan_depuis_decouverte(dec)
        if plan:
            profil["plan"] = plan
        mod_profil.enregistrer(PROFIL_CHEMIN, profil)
    else:
        # Le profil garde l'adresse affichée dans Réglages → Connexion.
        try:
            profil = mod_profil.charger(PROFIL_CHEMIN, creer=False)
            maison = profil.setdefault("maison", {})
            maison["url"] = url
            nom = (dec.get("home_assistant") or {}).get("nom")
            if nom:
                maison["nom"] = nom
            mod_profil.enregistrer(PROFIL_CHEMIN, profil)
        except Exception as exc:  # noqa: BLE001 - ne pas bloquer la connexion
            print(f"[jwdb] profil non mis à jour ({exc})", flush=True)
    demarrer_session(url, token)
    with VERROU:
        ETAT.update(brut=brut, decouverte=dec, maj=time.time(), erreur=None)
    publier()
    return 200, {
        "ok": True,
        "nom": (dec.get("home_assistant") or {}).get("nom") or "",
        "auth": auth_requise(),
    }


def rafraichir_donnees(profil: dict) -> None:
    """Reconstruit les données tout de suite (ex. changement des calendriers)."""
    with VERROU:
        brut = ETAT["brut"]
        dec = ETAT["decouverte"]
    if not brut or not dec:
        return
    try:
        donnees = construire_donnees(
            brut, dec, HA_CFG["url"], HA_CFG["token"], agenda=None, profil=profil
        )
    except Exception:  # noqa: BLE001
        return
    with VERROU:
        ETAT.update(donnees=donnees, maj=time.time())


# ---- code d'accès optionnel -------------------------------------------------

def code_environ() -> str:
    """Code imposé par l'environnement (PANNEAU_CODE), vide s'il est absent."""
    return os.environ.get("PANNEAU_CODE", "").strip()


def auth_requise() -> bool:
    """Le panneau demande-t-il un code ?"""
    return bool(CODE_HASH)


def _cookies(handler) -> SimpleCookie:
    c = SimpleCookie()
    try:
        c.load(handler.headers.get("Cookie") or "")
    except Exception:
        pass
    return c


def _cle_ancien_cookie(valeur: str) -> str:
    """Clé de révocation d'un cookie d'avant les sessions nommées (HMAC seul)."""
    return "ancien:" + hashlib.sha256(valeur.encode("utf-8")).hexdigest()[:16]


def _autorise(handler) -> bool:
    if not auth_requise():
        return True
    m = _cookies(handler).get("jwdb")
    if not m:
        return False
    identifiant = acces.session_valide(m.value, SECRET, CODE_HASH)
    if identifiant:
        return not _session_revoquee(identifiant)
    # Ancien cookie (HMAC seul) : encore accepté pour ne pas déconnecter les
    # écrans existants ; se déconnecter le révoque comme les nouveaux.
    if acces.jeton_valide(m.value, SECRET, CODE_HASH):
        return not _session_revoquee(_cle_ancien_cookie(m.value))
    return False


REVOQUES: dict[str, float] = {}      # identifiants de session déconnectés -> fin de validité
REVOQUES_CHEMIN = CONFIG_CHEMIN.with_name("sessions-revoquees.json")


def _charger_revoques() -> None:
    """Relit les déconnexions enregistrées (elles survivent à un redémarrage)."""
    try:
        donnees = json.loads(REVOQUES_CHEMIN.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return
    maintenant = time.time()
    if isinstance(donnees, dict):
        with VERROU:
            REVOQUES.update(
                {
                    str(k): float(v)
                    for k, v in donnees.items()
                    if isinstance(v, (int, float)) and v > maintenant
                }
            )


def _enregistrer_revoques() -> None:
    maintenant = time.time()
    with VERROU:
        a_garder = {k: v for k, v in REVOQUES.items() if v > maintenant}
    if not a_garder:
        try:
            REVOQUES_CHEMIN.unlink(missing_ok=True)
        except OSError:
            pass
        return
    try:
        tmp = REVOQUES_CHEMIN.with_suffix(".tmp")
        tmp.write_text(json.dumps(a_garder), encoding="utf-8")
        os.chmod(tmp, 0o600)
        os.replace(tmp, REVOQUES_CHEMIN)
    except OSError:
        pass


def _session_revoquee(identifiant: str) -> bool:
    with VERROU:
        fin = REVOQUES.get(identifiant)
        if fin is None:
            return False
        if fin <= time.time():
            REVOQUES.pop(identifiant, None)
            return False
        return True


def _revoquer_session(valeur: str) -> None:
    identifiant = acces.session_valide(valeur, SECRET, CODE_HASH)
    if not identifiant:
        if acces.jeton_valide(valeur, SECRET, CODE_HASH):
            identifiant = _cle_ancien_cookie(valeur)
        else:
            return
    with VERROU:
        REVOQUES[identifiant] = time.time() + acces.DUREE_COOKIE
    _enregistrer_revoques()


def _origine_locale(origine: str, hote: str) -> bool:
    """L'en-tête Origin désigne-t-il ce panneau (même hôte, http ou https) ?"""
    try:
        u = urllib.parse.urlsplit((origine or "").strip())
    except ValueError:
        return False
    return (
        u.scheme in ("http", "https")
        and bool(u.netloc)
        and u.netloc.lower() == (hote or "").strip().lower()
    )


def _hote_autorise(hote: str) -> bool:
    """Refuse les noms de domaine inconnus (protection contre le DNS rebinding).

    Les IP, les noms courts, .local/.lan/.home et Tailscale passent. Un domaine
    personnel s'ajoute avec JWDB_HOSTS=mon.domaine.fr.
    """
    h = (hote or "").strip().lower()
    if h.startswith("["):                     # [::1]:9142
        h = h[1:h.find("]")] if "]" in h else h[1:]
    else:
        h = h.split(":")[0]
    if not h:
        return False
    if h in ("localhost", "127.0.0.1", "::1"):
        return True
    if re.match(r"^\d{1,3}(\.\d{1,3}){3}$", h):
        return True
    if "." not in h:
        return True
    if h.endswith((".local", ".lan", ".home", ".ts.net")):
        return True
    extras = {
        x.strip().lower()
        for x in os.environ.get("JWDB_HOSTS", "").split(",")
        if x.strip()
    }
    return h in extras


def _adresse_privee(adresse: str) -> bool:
    try:
        ip = ipaddress.ip_address(adresse)
    except ValueError:
        return False
    return ip.is_private or ip.is_loopback


def _ip_client(handler) -> str:
    """Adresse à compter pour les essais de code.

    Derrière un reverse proxy, la vraie adresse du client est la première
    entrée de X-Forwarded-For. Elle n'est crue que si l'administrateur a
    déclaré le proxy avec JWDB_PROXY=1 et que la connexion vient d'une adresse
    privée : sinon n'importe quel appareil du réseau pourrait changer cet
    en-tête à chaque essai et échapper au blocage après 10 échecs.
    """
    directe = handler.client_address[0]
    proxy = os.environ.get("JWDB_PROXY", "").strip().lower() in ("1", "true", "oui", "yes")
    if not proxy:
        return directe
    # Dernière entrée : celle ajoutée par le proxy. La plupart des reverse
    # proxy (nginx, Caddy) ajoutent la vraie adresse à la suite de ce que le
    # client a envoyé : prendre la première laisserait le client choisir.
    xff = (handler.headers.get("X-Forwarded-For") or "").split(",")[-1].strip()
    if xff and _adresse_privee(directe) and len(xff) <= 64:
        try:
            ipaddress.ip_address(xff)
            return xff
        except ValueError:
            pass
    return directe


def _trop_de_tentatives(ip: str) -> bool:
    """Cinq essais par minute et par adresse, et blocage après trop d'échecs.

    Un code de 4 caractères se laisse deviner par force brute : 5 essais par
    minute ne suffisent pas, d'où le blocage de 10 minutes dès 10 échecs en
    10 minutes. Le blocage est en mémoire : redémarrer le panneau le lève.
    """
    maintenant = time.time()
    with VERROU:
        fin = BLOCAGES.get(ip)
        if fin and fin > maintenant:
            return True
        essais = [t for t in TENTATIVES.get(ip, []) if maintenant - t < 600]
        TENTATIVES[ip] = essais
        if len(essais) >= 10:
            BLOCAGES[ip] = maintenant + 600
            TENTATIVES[ip] = []
            return True
        if len([t for t in essais if maintenant - t < 60]) >= 5:
            return True
        # Plafond global : un client qui change d'adresse annoncée ou dispose de
        # plusieurs adresses du réseau ne doit pas multiplier les essais.
        toutes = [t for t in TENTATIVES.get("*", []) if maintenant - t < 60]
        TENTATIVES["*"] = toutes
        if len(toutes) >= 30:
            return True
        essais.append(maintenant)
        toutes.append(maintenant)
        return False


# ---------------- écran de veille : cadre photo ----------------
ECRAN_EXTS = {
    ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png",
    ".webp": "image/webp", ".gif": "image/gif", ".bmp": "image/bmp",
}


def _ecran_dossier(profil) -> "pathlib.Path | None":
    """Dossier de photos configuré dans le profil (lecture seule), résolu."""
    ecran = profil.get("ecran") if isinstance(profil, dict) else None
    demande = str((ecran or {}).get("photos_dossier") or "").strip() if isinstance(ecran, dict) else ""
    if not demande or "\x00" in demande:
        return None
    try:
        dossier = pathlib.Path(demande).expanduser()
        if not dossier.is_dir():
            return None
        return dossier.resolve()
    except (OSError, RuntimeError, ValueError):
        return None


def photos_ecran(profil) -> tuple[str, list[str], str]:
    """Liste triée des photos du dossier ; renvoie (dossier, noms, erreur)."""
    ecran = profil.get("ecran") if isinstance(profil, dict) else None
    demande = str((ecran or {}).get("photos_dossier") or "").strip() if isinstance(ecran, dict) else ""
    if not demande:
        return "", [], ""
    dossier = _ecran_dossier(profil)
    if dossier is None:
        return demande, [], "dossier introuvable ou illisible"
    noms = lister_images(dossier)
    return str(dossier), noms[:3000], ""


PHOTOS_TAILLE_MAX = 25 * 1024 * 1024  # 25 Mo par photo envoyée depuis le navigateur


def dossier_photos_gere() -> pathlib.Path:
    """Dossier des photos envoyées depuis le navigateur, à côté du profil (volume /data en Docker)."""
    d = PROFIL_CHEMIN.parent / "photos"
    d.mkdir(parents=True, exist_ok=True)
    return d


def precharger_photos_des_themes() -> list[str]:
    """Recopie les fonds des thèmes (web/fonds/*.jpg) dans le dossier photos géré.

    Au premier démarrage ils sont copiés (Yorugao.jpg, Sakura.jpg…) ; ensuite on les
    rafraîchit seulement s'ils ont changé. Une photo retirée par l'utilisateur via
    « Gérer les photos » n'est pas remise (liste des copies dans .fonds-precharges.json).
    Si le profil ne désigne aucun dossier de photos, pointe sur le dossier géré.
    """
    source = RACINE / "web" / "fonds"
    try:
        dossier = dossier_photos_gere()
    except OSError:
        return []
    etat_f = dossier / ".fonds-precharges.json"
    try:
        deja = set(json.loads(etat_f.read_text(encoding="utf-8")).get("copies") or [])
    except Exception:  # noqa: BLE001
        deja = set()
    ajoutes = []
    for fond in sorted(source.glob("*.jpg")):
        cible_nom = fond.stem[:1].upper() + fond.stem[1:] + ".jpg"
        cible = dossier / cible_nom
        try:
            if cible_nom in deja:
                if not cible.exists():
                    continue  # retirée par l'utilisateur : on la laisse retirée
                if cible.stat().st_mtime >= fond.stat().st_mtime:
                    continue  # déjà à jour
                shutil.copy2(fond, cible)
            else:
                if cible.exists():
                    deja.add(cible_nom)  # nom déjà pris par une photo à l'utilisateur
                    continue
                shutil.copy2(fond, cible)
                deja.add(cible_nom)
            ajoutes.append(cible_nom)
        except OSError:
            continue
    try:
        tmp = dossier / (".fonds-precharges." + secrets.token_hex(4) + ".tmp")
        tmp.write_text(json.dumps({"copies": sorted(deja)}, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, etat_f)
    except OSError:
        pass
    # profil : si aucun dossier de photos n'est désigné, prendre le dossier géré
    try:
        profil = mod_profil.charger(PROFIL_CHEMIN, creer=False)
        ecran = profil.get("ecran") if isinstance(profil, dict) else None
        if isinstance(ecran, dict) and not str(ecran.get("photos_dossier") or "").strip():
            ecran["photos_dossier"] = str(dossier)
            mod_profil.enregistrer(PROFIL_CHEMIN, profil)
    except Exception:  # noqa: BLE001
        pass
    return ajoutes


def lister_images(dossier: pathlib.Path) -> list[str]:
    """Noms de fichiers image d'un dossier, triés, sans les fichiers cachés."""
    try:
        return sorted(
            n for n in os.listdir(dossier)
            if not n.startswith(".")
            and pathlib.Path(n).suffix.lower() in ECRAN_EXTS
            and (dossier / n).is_file()
        )
    except OSError:
        return []


def type_image_octets(octets: bytes) -> str:
    """Extension déduite du contenu (jamais du nom), ou '' si ce n'est pas une image acceptée."""
    if octets[:8] == b"\x89PNG\r\n\x1a\n":
        return ".png"
    if octets[:3] == b"\xff\xd8\xff":
        return ".jpg"
    if octets[:6] in (b"GIF87a", b"GIF89a"):
        return ".gif"
    if octets[:4] == b"RIFF" and octets[8:12] == b"WEBP":
        return ".webp"
    if octets[:2] == b"BM":
        return ".bmp"
    return ""


def nom_photo_propre(nom: str) -> str:
    """Nom de fichier sûr pour une photo envoyée (jamais de chemin, jamais caché)."""
    base = str(nom or "").replace("\\", "/").split("/")[-1].strip()
    base = unicodedata.normalize("NFC", base)[:120]
    base = "".join(ch if (ch.isalnum() or ch in "._- ") else "_" for ch in base).strip(" .")
    return base or "photo"


def photo_dans_dossier(dossier, nom: str) -> "pathlib.Path | None":
    """Chemin d'une photo d'un dossier donné ; refuse tout nom hors dossier."""
    if not nom or "/" in nom or "\\" in nom or "\x00" in nom or nom.startswith("."):
        return None
    if dossier is None:
        return None
    if pathlib.Path(nom).suffix.lower() not in ECRAN_EXTS:
        return None
    try:
        dossier = pathlib.Path(dossier).resolve()
        resolu = (dossier / nom).resolve()
        if resolu.parent != dossier or not resolu.is_file():
            return None
    except OSError:
        return None
    return resolu


def photo_ecran_chemin(profil, nom: str) -> "pathlib.Path | None":
    """Chemin d'une photo du dossier configuré ; refuse tout nom hors dossier."""
    return photo_dans_dossier(_ecran_dossier(profil), nom)


class Serveur(ThreadingHTTPServer):
    """Serveur à threads, avec un plafond de connexions simultanées.

    Sans plafond, une rafale de connexions ouvre autant de threads que demandé
    (le flux SSE garde le sien ouvert). Au-delà, la connexion reçoit un 503 et
    est fermée tout de suite.
    """

    daemon_threads = True

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._places = threading.BoundedSemaphore(MAX_CONNEXIONS)

    def process_request(self, request, client_address) -> None:
        if not self._places.acquire(blocking=False):
            # `request` est le socket de socketserver ; getattr évite seulement
            # une annotation fausse (le stub de socketserver le type comme un tuple).
            envoi = getattr(request, "sendall", None)
            if envoi is not None:
                try:
                    envoi(
                        b"HTTP/1.1 503 Service Unavailable\r\nContent-Length: 0\r\n"
                        b"Connection: close\r\n\r\n"
                    )
                except OSError:
                    pass
            self.shutdown_request(request)
            return
        try:
            super().process_request(request, client_address)
        except Exception:
            self._places.release()
            raise

    def process_request_thread(self, request, client_address) -> None:
        try:
            super().process_request_thread(request, client_address)
        finally:
            self._places.release()


class Handler(BaseHTTPRequestHandler):
    # HTTP/1.1 : les réponses ont un Content-Length (ou « Connection: close »
    # pour le flux SSE), donc les connexions peuvent rester ouvertes.
    protocol_version = "HTTP/1.1"
    # Une connexion gardée ouverte et silencieuse (tablette en veille, Wi-Fi
    # coupé) rendait sa place pour toujours : au bout de 64, plus personne ne
    # pouvait se connecter (503). Le flux /events écrit un ping toutes les
    # 20 s, il reste donc largement sous ce délai.
    timeout = 30

    def log_message(self, fmt, *args):  # silence
        pass

    def _entetes(self, html: bool = False) -> None:
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "no-referrer")
        if html:
            self.send_header(
                "Content-Security-Policy",
                "default-src 'self'; img-src 'self' data:; "
                "style-src 'self' 'unsafe-inline'; script-src 'self' 'unsafe-inline'; "
                "connect-src 'self'; font-src 'self'; frame-ancestors 'none'",
            )

    def _vider(self) -> None:
        """Avale le corps d'une requête refusée avant de répondre.

        Sans cela, sur une connexion HTTP/1.1 gardée ouverte, le corps non lu
        serait pris pour la requête suivante (réponse 400 en prime).
        """
        try:
            n = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            n = 0
        if getattr(self, "_corps", None) is not None:
            return                      # corps JSON déjà lu au début de do_POST
        if 0 < n <= 65536:
            try:
                self.rfile.read(n)
            except OSError:
                pass
        elif n > 65536:
            self.close_connection = True

    def _json(self, code: int, obj) -> None:
        corps = json.dumps(obj, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(corps)))
        self.send_header("Cache-Control", "no-store")
        self._entetes()
        self.end_headers()
        self.wfile.write(corps)

    def _html(self, corps: bytes, code: int = 200) -> None:
        self.send_response(code)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(corps)))
        self.send_header("Cache-Control", "no-store")
        self._entetes(html=True)
        self.end_headers()
        self.wfile.write(corps)

    def _rediriger(self, cible: str) -> None:
        self.send_response(302)
        self.send_header("Location", cible)
        self.send_header("Content-Length", "0")
        self._entetes(html=True)
        self.end_headers()

    def _cookie_session(self, valeur: str, duree: int) -> None:
        # Secure dès que la requête arrive par HTTPS (reverse proxy) ; en HTTP local
        # le navigateur refuserait le cookie et la connexion ne tiendrait pas.
        secure = (
            "; Secure"
            if (self.headers.get("X-Forwarded-Proto") or "").strip().lower() == "https"
            else ""
        )
        self.send_header(
            "Set-Cookie",
            f"jwdb={valeur}; Path=/; HttpOnly; SameSite=Lax{secure}; Max-Age={duree}",
        )

    def _lire_json(self, maxi: int) -> dict:
        corps = getattr(self, "_corps", None)
        if corps is None:
            n = int(self.headers.get("Content-Length") or 0)
            if n <= 0 or n > maxi:
                raise ValueError("Corps vide ou trop volumineux.")
            corps = self.rfile.read(n)
        elif len(corps) > maxi:
            raise ValueError("Corps vide ou trop volumineux.")
        donnees = json.loads(corps.decode())
        if not isinstance(donnees, dict):
            raise ValueError("Corps JSON invalide.")
        return donnees

    def _connexion(self) -> None:
        ip = _ip_client(self)
        if _trop_de_tentatives(ip):
            self._vider()
            self._json(429, {
                "ok": False,
                "erreur": "Trop de tentatives. Réessaie dans une minute.",
            })
            return
        try:
            corps = self._lire_json(1024)
        except (ValueError, json.JSONDecodeError) as exc:
            self._json(400, {"ok": False, "erreur": str(exc)})
            return
        if not auth_requise():
            self._json(200, {"ok": True})
            return
        if not acces.verifier(str(corps.get("code") or ""), CODE_HASH):
            self._json(401, {"ok": False, "erreur": "Code incorrect."})
            return
        reponse = json.dumps({"ok": True}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(reponse)))
        self.send_header("Cache-Control", "no-store")
        self._cookie_session(
            acces.jeton_session(SECRET, CODE_HASH, secrets.token_hex(12)), acces.DUREE_COOKIE
        )
        self._entetes()
        self.end_headers()
        self.wfile.write(reponse)

    def _flux(self) -> None:
        """Server-Sent Events : l'écran ne redemande jamais rien, il reçoit."""
        q: queue.Queue = queue.Queue(maxsize=8)
        with VERROU:
            trop = len(ABONNES) >= MAX_ABONNES
            if not trop:
                ABONNES.append(q)
        if trop:
            self._json(503, {"ok": False, "erreur": "Trop d'écrans connectés."})
            return
        self.close_connection = True
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Connection", "close")
        self.send_header("X-Accel-Buffering", "no")
        self._entetes(html=True)
        self.end_headers()
        try:
            self.wfile.write(
                b"data: " + json.dumps(payload_etat(), ensure_ascii=False).encode() + b"\n\n"
            )
            self.wfile.flush()
            while True:
                try:
                    corps = q.get(timeout=20)
                except queue.Empty:
                    # Un vrai message, pas un commentaire « : ping » : le client
                    # le reçoit dans onmessage et sait que le flux est vivant.
                    self.wfile.write(b'data: {"ping": 1}\n\n')
                    self.wfile.flush()
                    continue
                self.wfile.write(b"data: " + corps.encode() + b"\n\n")
                self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError, OSError):
            pass
        finally:
            with VERROU:
                if q in ABONNES:
                    ABONNES.remove(q)

    def _fond(self) -> None:
        try:
            n = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            self._json(400, {"ok": False, "erreur": "Longueur invalide."})
            return
        if n <= 0:
            self._json(400, {"ok": False, "erreur": "Image vide."})
            return
        if n > 4 * 1024 * 1024:
            self._json(413, {"ok": False, "erreur": "Image trop lourde (4 Mo maximum)."})
            return
        ctype = (self.headers.get("Content-Type") or "").split(";", 1)[0].strip().lower()
        if ctype != "image/jpeg":
            self._json(415, {"ok": False, "erreur": "Format d'image non pris en charge."})
            return
        corps = self.rfile.read(n)
        if len(corps) != n or not corps.startswith(b"\xff\xd8\xff"):
            self._json(400, {"ok": False, "erreur": "Image JPEG invalide."})
            return
        tmp = FOND_CHEMIN.with_name(f".fond-{secrets.token_hex(6)}.tmp")
        try:
            FOND_CHEMIN.parent.mkdir(parents=True, exist_ok=True)
            tmp.write_bytes(corps)
            os.chmod(tmp, 0o600)
            os.replace(tmp, FOND_CHEMIN)
        except OSError as exc:
            tmp.unlink(missing_ok=True)
            print(f"[jwdb] image de fond non enregistrée ({exc})", flush=True)
            self._json(500, {"ok": False, "erreur": "Impossible d'enregistrer l'image."})
            return
        self._json(200, {"ok": True, "image": str(int(time.time()))})

    def _photo_vehicule(self) -> None:
        """La photo de la carte Véhicule, servie une fois et mise en cache.

        Elle n'est plus renvoyée dans les poussées de découverte ; elle reste
        dans le profil complet de connexion/enregistrement, pour l'aperçu des
        réglages. Le type est limité aux images raster : un data URL SVG ne doit
        pas pouvoir s'exécuter sur l'origine du panneau.
        """
        try:
            p = mod_profil.charger(PROFIL_CHEMIN, creer=False)
        except Exception:  # noqa: BLE001
            p = {}
        options = ((p.get("cartes") or {}).get("vehicule") or {}).get("options") or {}
        valeur = options.get("image") if isinstance(options, dict) else None
        img = valeur if isinstance(valeur, str) else ""
        if not img.startswith("data:") or "," not in img:
            self._json(404, {"erreur": "aucune photo"})
            return
        entete, _, b64 = img.partition(",")
        mime = (entete[5:].split(";")[0] or "image/png").strip().lower()
        if mime not in ("image/png", "image/jpeg", "image/webp"):
            self._json(415, {"erreur": "format de photo non pris en charge"})
            return
        try:
            octets = base64.b64decode(b64)
        except Exception:  # noqa: BLE001
            self._json(404, {"erreur": "photo illisible"})
            return
        self.send_response(200)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(octets)))
        self.send_header("Cache-Control", "public, max-age=31536000, immutable")
        self.send_header("Content-Security-Policy", "default-src 'none'; sandbox")
        self._entetes()
        self.end_headers()
        self.wfile.write(octets)

    def _ecran_photo_envoyer(self) -> None:
        """Reçoit une photo depuis le navigateur (corps brut) et l'enregistre dans le dossier géré."""
        qs = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
        nom = (qs.get("nom") or [""])[0]
        try:
            n = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            n = 0
        if n <= 0:
            self._json(400, {"ok": False, "erreur": "fichier vide"})
            return
        if n > PHOTOS_TAILLE_MAX:
            self._json(413, {"ok": False, "erreur": "photo trop lourde (25 Mo maximum)"})
            return
        octets = self.rfile.read(n)
        ext = type_image_octets(octets[:16])
        if not ext:
            self._json(415, {"ok": False, "erreur": "ce fichier n'est pas une image acceptée (jpg, png, webp, gif, bmp)"})
            return
        try:
            dossier = dossier_photos_gere()
        except OSError:
            self._json(500, {"ok": False, "erreur": "dossier de photos inaccessible"})
            return
        tige = pathlib.Path(nom_photo_propre(nom)).stem[:110] or "photo"
        candidat = dossier / (tige + ext)
        k = 1
        while candidat.exists():
            candidat = dossier / (f"{tige}-{k}{ext}")
            k += 1
        tmp = dossier / (".envoi-" + secrets.token_hex(6) + ext)
        try:
            tmp.write_bytes(octets)
            os.replace(tmp, candidat)
        except OSError:
            try:
                tmp.unlink()
            except OSError:
                pass
            self._json(500, {"ok": False, "erreur": "enregistrement impossible"})
            return
        self._json(200, {"ok": True, "nom": candidat.name, "dossier": str(dossier.resolve()), "taille": len(octets)})

    def _ecran_photo_supprimer(self) -> None:
        """Retire une photo du dossier géré (jamais ailleurs)."""
        try:
            corps = self._lire_json(2048)
        except (ValueError, json.JSONDecodeError) as exc:
            self._json(400, {"ok": False, "erreur": str(exc)})
            return
        nom = str(corps.get("nom") or "")
        if (not nom or "/" in nom or "\\" in nom or "\x00" in nom or nom.startswith(".")
                or pathlib.Path(nom).suffix.lower() not in ECRAN_EXTS):
            self._json(400, {"ok": False, "erreur": "nom invalide"})
            return
        try:
            dossier = dossier_photos_gere().resolve()
            cible = (dossier / nom).resolve()
        except OSError:
            self._json(500, {"ok": False, "erreur": "dossier de photos inaccessible"})
            return
        if cible.parent != dossier or not cible.is_file():
            self._json(404, {"ok": False, "erreur": "photo introuvable"})
            return
        try:
            cible.unlink()
        except OSError:
            self._json(500, {"ok": False, "erreur": "suppression impossible"})
            return
        self._json(200, {"ok": True})

    def _statique(self, fichier: pathlib.Path, ctype: str,
                  cache: str = "public, max-age=86400") -> None:
        if not fichier.exists():
            self._json(404, {"erreur": "inconnu"})
            return
        data = fichier.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", cache)
        self._entetes()
        self.end_headers()
        self.wfile.write(data)


    def _ecran_photos(self) -> None:
        """Liste les photos disponibles dans le dossier configuré (lecture seule)."""
        try:
            p = mod_profil.charger(PROFIL_CHEMIN, creer=False)
        except Exception:  # noqa: BLE001
            p = {}
        dossier, noms, erreur = photos_ecran(p)
        try:
            gere = dossier_photos_gere()
            noms_gere = lister_images(gere)[:3000]
            gere_txt = str(gere.resolve())
        except OSError:
            noms_gere, gere_txt = [], ""
        self._json(200, {
            "ok": True,
            "dossier": dossier,
            "trouve": bool(dossier) and not erreur,
            "photos": noms,
            "total": len(noms),
            "erreur": erreur,
            "gere": gere_txt,
            "photos_gere": noms_gere,
            "total_gere": len(noms_gere),
        })

    def _ecran_photo(self) -> None:
        """Sert une photo du dossier configuré ; jamais de chemin fourni par le client."""
        qs = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
        nom = (qs.get("nom") or [""])[0]
        gere = (qs.get("gere") or ["0"])[0].lower() in ("1", "oui", "true")
        if gere:
            try:
                chemin = photo_dans_dossier(dossier_photos_gere(), nom)
            except OSError:
                chemin = None
        else:
            try:
                p = mod_profil.charger(PROFIL_CHEMIN, creer=False)
            except Exception:  # noqa: BLE001
                p = {}
            chemin = photo_ecran_chemin(p, nom)
        if chemin is None:
            self._json(404, {"erreur": "photo introuvable"})
            return
        mime = ECRAN_EXTS[chemin.suffix.lower()]
        try:
            data = chemin.read_bytes()
        except OSError:
            self._json(404, {"erreur": "photo illisible"})
            return
        self.send_response(200)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "private, max-age=60" if gere else "private, max-age=300")
        self.send_header("Content-Security-Policy", "default-src 'none'; sandbox")
        self._entetes()
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        chemin = self.path.split("?", 1)[0]
        if not _hote_autorise(self.headers.get("Host", "")):
            self._json(421, {"erreur": "hôte non autorisé"})
            return
        public = (
            chemin in ("/connexion", "/api/sante")
            or chemin.startswith("/fonts/")
            or chemin in ("/favicon.svg", "/manifest.webmanifest")
        )
        if not public and not _autorise(self):
            if chemin.startswith("/api/") or chemin == "/fond.jpg" or chemin.startswith("/fonds/"):
                self._json(401, {"ok": False, "erreur": "Code d'accès requis."})
            else:
                self._rediriger("/connexion?suite=" + urllib.parse.quote(self.path))
            return
        if chemin == "/connexion":
            if not auth_requise():
                self._rediriger("/")
                return
            self._html(CONNEXION.read_bytes())
            return
        if chemin == "/bienvenue" or (
            chemin in ("/", "/index.html") and not PRET["ok"]
        ):
            self._html(BIENVENUE.read_bytes())
            return
        if chemin in ("/", "/index.html", "/reglages"):
            self._html(PAGE.read_bytes())
            return
        if chemin == "/favicon.svg":
            self._statique(FAVICON, "image/svg+xml")
            return
        if chemin == "/manifest.webmanifest":
            self._statique(MANIFESTE, "application/manifest+json")
            return
        if chemin.startswith("/fonts/"):
            nom = chemin.rsplit("/", 1)[-1]
            if not re.match(r"^[a-z0-9._-]+\.woff2$", nom):
                self._json(404, {"erreur": "inconnu"})
                return
            self._statique(
                RACINE / "web" / "fonts" / nom, "font/woff2",
                cache="public, max-age=31536000",
            )
            return
        if chemin == "/photo-vehicule":
            self._photo_vehicule()
            return
        if chemin == "/fond.jpg":
            self._statique(FOND_CHEMIN, "image/jpeg", cache="no-store")
            return
        if chemin.startswith("/fonds/"):
            nom = chemin.rsplit("/", 1)[-1]
            m = re.match(r"^([a-z0-9_-]+)\.(jpg|png|webp)$", nom)
            if not m:
                self._json(404, {"erreur": "inconnu"})
                return
            mime = {"jpg": "image/jpeg", "png": "image/png", "webp": "image/webp"}[m.group(2)]
            self._statique(
                RACINE / "web" / "fonds" / nom, mime,
                cache="public, max-age=86400",
            )
            return
        if chemin == "/api/sante":
            # Route publique : on ne renvoie pas le message d'erreur brut de la
            # boucle Home Assistant (il peut contenir une adresse ou une URL interne).
            self._json(200, {
                "ok": True,
                "version": VERSION,
                "demarrage": DEMARRE,
                "configure": bool(HA_CFG["url"]),
                "auth": auth_requise(),
                "erreur": "Home Assistant injoignable" if ETAT["erreur"] else None,
                "ha_ok": bool(HA_CFG["url"]) and ETAT["erreur"] is None,
            })
            return
        if chemin == "/api/ecran/photos":
            self._ecran_photos()
            return
        if chemin == "/api/ecran/photo":
            self._ecran_photo()
            return
        if chemin == "/api/maj/annonce":
            self._json(200, {"ok": True, **lire_annonce()})
            return
        if chemin == "/api/maj/commits":
            local, distant = _commit_local(), _commit_distant()
            a_venir = _commits_entre(local, distant) if (local and distant and local != distant) else []
            self._json(200, {
                "ok": True,
                "commit": local,
                "commit_distant": distant,
                "a_venir": a_venir,
                "derniers": _derniers_commits(),
            })
            return
        if chemin == "/api/maj":
            qs = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
            frais = (qs.get("frais") or [""])[0] not in ("", "0")
            self._json(200, {"ok": True, **etat_maj(frais=frais)})
            return
        if chemin == "/api/config":
            self._json(200, {
                "url": HA_CFG["url"],
                "fuseau": str(FUSEAU),
                "auth": auth_requise(),
            })
            return
        if chemin == "/events":
            self._flux()
            return
        if chemin == "/api/etat":
            qs = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
            leger = (qs.get("leger") or [""])[0] not in ("", "0")
            self._json(200, payload_etat(complet=not leger))
            return
        if chemin == "/api/energie":
            qs = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
            jour = (qs.get("jour") or [None])[0]
            with VERROU:
                dec = ETAT["decouverte"] or {}
                etats = _etats(ETAT["brut"] or {})
            if not HA_CFG["url"] or not dec.get("familles"):
                self._json(200, {"ok": False, "energie": {
                    "indisponible": True,
                    "raison": "Home Assistant n'est pas encore connecté.",
                }})
                return
            try:
                profil = mod_profil.charger(PROFIL_CHEMIN, creer=False)
            except Exception:
                profil = mod_profil.profil_vierge()
            try:
                donnees = energie_jour(HA_CFG["url"], HA_CFG["token"], dec, profil, jour, etats=etats)
            except Exception as err:
                print(f"[jwdb] énergie indisponible ({err})", flush=True)
                self._json(200, {"ok": False, "energie": {
                    "indisponible": True,
                    "raison": "Les données d'énergie sont momentanément indisponibles.",
                }})
                return
            self._json(200, {"ok": True, "energie": donnees})
            return
        if chemin == "/api/bourse":
            qs = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
            terme = (qs.get("recherche") or [""])[0].strip()
            if terme:
                try:
                    self._json(200, {"ok": True, "resultats": bourse_recherche(terme)})
                except Exception as err:  # noqa: BLE001 - réseau
                    print(f"[jwdb] recherche bourse indisponible ({err})", flush=True)
                    self._json(200, {"ok": False, "resultats": [],
                                     "raison": "Recherche momentanément indisponible."})
                return
            indice = (qs.get("indice") or [""])[0]
            periode = (qs.get("periode") or ["1D"])[0]
            favoris = [s for s in (qs.get("favoris") or [""])[0].split(",") if s.strip()]
            try:
                donnees = bourse_page(indice, periode, favoris)
            except Exception as err:  # noqa: BLE001 - réseau
                print(f"[jwdb] bourse indisponible ({err})", flush=True)
                self._json(200, {"ok": False, "bourse": {
                    "indisponible": True,
                    "raison": "Les cours sont momentanément indisponibles.",
                }})
                return
            self._json(200, {"ok": True, "bourse": donnees})
            return
        if chemin == "/api/agenda":
            qs = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
            vue = (qs.get("vue") or ["semaine"])[0]
            debut = (qs.get("debut") or [None])[0]
            with VERROU:
                dec = ETAT["decouverte"] or {}
                brut = ETAT["brut"] or {}
            if not HA_CFG["url"] or not dec.get("familles"):
                self._json(200, {"ok": False, "agenda": {
                    "indisponible": True,
                    "raison": "Home Assistant n'est pas encore connecté.",
                }})
                return
            try:
                profil = mod_profil.charger(PROFIL_CHEMIN, creer=False)
            except Exception:
                profil = mod_profil.profil_vierge()
            try:
                donnees = agenda_page(HA_CFG["url"], HA_CFG["token"], dec, profil, brut,
                                      vue=vue, debut=debut)
            except Exception as err:
                print(f"[jwdb] agenda indisponible ({err})", flush=True)
                self._json(200, {"ok": False, "agenda": {
                    "indisponible": True,
                    "raison": "L'agenda est momentanément indisponible.",
                }})
                return
            self._json(200, {"ok": True, "agenda": donnees})
            return
        if chemin == "/api/cameras":
            with VERROU:
                dec = ETAT["decouverte"] or {}
            self._json(200, {"ok": True, "cameras": [
                {"entite": c["entity_id"], "nom": c.get("nom") or c["entity_id"],
                 "etat": c.get("etat")}
                for c in cameras_utiles(dec)
            ]})
            return
        if chemin.startswith("/api/camera/"):
            eid = urllib.parse.unquote(chemin[len("/api/camera/"):])
            with VERROU:
                dec = ETAT["decouverte"] or {}
            if not any(c["entity_id"] == eid for c in cameras_utiles(dec)):
                self._json(404, {"erreur": "caméra inconnue"})
                return
            try:
                ctype, corps = camera_image(HA_CFG["url"], HA_CFG["token"], eid)
            except Exception as err:
                print(f"[jwdb] caméra indisponible ({err})", flush=True)
                self._json(502, {"erreur": "Caméra indisponible pour le moment."})
                return
            # Le type annoncé par Home Assistant n'est pas recopié tel quel : seul
            # un vrai type d'image passe, sinon on force image/jpeg.
            ctype = (ctype or "").split(";", 1)[0].strip().lower()
            if not ctype.startswith("image/"):
                ctype = "image/jpeg"
            self.send_response(200)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(corps)))
            self.send_header("Cache-Control", "no-store")
            self._entetes()
            self.end_headers()
            self.wfile.write(corps)
            return
        self._json(404, {"erreur": "inconnu"})

    def do_POST(self):
        global CODE_HASH
        chemin = self.path.split("?", 1)[0]
        self._corps = None
        hote = self.headers.get("Host", "")
        if not _hote_autorise(hote):
            self._vider()
            self._json(421, {"erreur": "hôte non autorisé"})
            return
        # CSRF : en navigateur, l'en-tête Origin dit d'où vient la requête. Il doit
        # désigner ce panneau ; un service voisin sur la même adresse IP (autre port)
        # est refusé. Sec-Fetch-Site est vérifié quand le navigateur l'envoie.
        origine = self.headers.get("Origin")
        if origine and not _origine_locale(origine, hote):
            self._vider()
            self._json(403, {"ok": False, "erreur": "Origine refusée."})
            return
        site = (self.headers.get("Sec-Fetch-Site") or "").strip().lower()
        if site and site not in ("same-origin", "none"):
            self._vider()
            self._json(403, {"ok": False, "erreur": "Origine refusée."})
            return
        # Toutes les routes POST parlent JSON, sauf les deux envois d'image qui
        # portent leur propre type. Sans ce contrôle, un formulaire texte pourrait
        # poster du JSON sans CORS.
        if chemin not in ("/api/fond", "/api/ecran/photos/envoyer"):
            ctype = (self.headers.get("Content-Type") or "").split(";", 1)[0].strip().lower()
            if ctype != "application/json":
                self._vider()
                self._json(415, {"ok": False, "erreur": "Content-Type application/json attendu."})
                return
            # Le corps JSON est lu tout de suite, même par les routes qui n'en
            # ont pas besoin : sinon il resterait dans la connexion HTTP/1.1 et
            # serait pris pour la requête suivante.
            try:
                taille = int(self.headers.get("Content-Length") or 0)
            except ValueError:
                taille = 0
            if taille > 200000:
                self.close_connection = True
            elif taille > 0:
                self._corps = self.rfile.read(taille)
        if chemin == "/api/connexion":
            self._connexion()
            return
        if not _autorise(self):
            self._vider()
            self._json(401, {"ok": False, "erreur": "Code d'accès requis."})
            return
        if chemin == "/api/ecran/photos/envoyer":
            self._ecran_photo_envoyer()
            return
        if chemin == "/api/ecran/photos/supprimer":
            self._ecran_photo_supprimer()
            return
        if chemin == "/api/fond":
            self._fond()
            return
        if chemin == "/api/code":
            try:
                corps = self._lire_json(1024)
            except (ValueError, json.JSONDecodeError) as exc:
                self._json(400, {"ok": False, "erreur": str(exc)})
                return
            if code_environ():
                self._json(400, {
                    "ok": False,
                    "erreur": "Le code est géré par la variable PANNEAU_CODE.",
                })
                return
            code = str(corps.get("code") or "").strip()
            if code and not acces.code_acceptable(code):
                self._json(400, {
                    "ok": False,
                    "erreur": "Le code doit faire au moins 4 caractères, sans espace.",
                })
                return
            ancien = CODE_HASH
            CODE_HASH = acces.hacher(code)
            try:
                ecrire_config(
                    CONFIG_CHEMIN, HA_CFG["url"], HA_CFG["token"], code_hash=CODE_HASH
                )
            except OSError as exc:
                CODE_HASH = ancien
                print(f"[jwdb] code non enregistré ({exc})", flush=True)
                self._json(500, {
                    "ok": False,
                    "erreur": "Impossible d'enregistrer le code.",
                })
                return
            publier()
            self._json(200, {"ok": True, "auth": auth_requise()})
            return
        if chemin == "/api/deconnexion":
            m = _cookies(self).get("jwdb")
            if m and m.value:
                _revoquer_session(m.value)
            reponse = b'{"ok": true}'
            self.send_response(200)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(reponse)))
            self.send_header("Cache-Control", "no-store")
            self._cookie_session("", 0)
            self._entetes()
            self.end_headers()
            self.wfile.write(reponse)
            return
        if chemin == "/api/configurer":
            try:
                corps = self._lire_json(8192)
                code, rep = configurer(
                    str(corps.get("url") or ""),
                    str(corps.get("token") or ""),
                    code=(str(corps["code"]) if corps.get("code") is not None else None),
                    forcer=bool(corps.get("forcer")),
                )
            except (ValueError, json.JSONDecodeError) as exc:
                code, rep = 400, {"ok": False, "erreur": str(exc)}
            self._json(code, rep)
            return
        if chemin == "/api/maj/annonce/vu":
            code, rep = marquer_annonce_vue()
            self._json(code, rep)
            return
        if chemin == "/api/maj":
            code, rep = lancer_maj()
            self._json(code, rep)
            return
        if chemin == "/api/jeton":
            try:
                corps = self._lire_json(4096)
                code, rep = changer_jeton(str(corps.get("token") or ""))
            except (ValueError, json.JSONDecodeError) as exc:
                code, rep = 400, {"ok": False, "erreur": str(exc)}
            self._json(code, rep)
            return
        if chemin == "/api/plan/generer":
            code, rep = generer_plan()
            self._json(code, rep)
            return
        if chemin == "/api/lampe":
            try:
                corps = self._lire_json(4096)
                code, rep = commander_lampe(str(corps.get("entite") or ""), corps)
            except (ValueError, json.JSONDecodeError) as exc:
                code, rep = 400, {"ok": False, "erreur": str(exc)}
            self._json(code, rep)
            return
        if chemin != "/api/profil":
            self._json(404, {"erreur": "inconnu"})
            return
        try:
            modification = self._lire_json(mod_profil.TAILLE_MAX + 4096)
            actuel = mod_profil.charger(PROFIL_CHEMIN, creer=False)
            if not PROFIL_CHEMIN.exists():
                with VERROU:
                    dec = ETAT["decouverte"]
                if dec:
                    actuel = mod_profil.depuis_decouverte(dec, HA_CFG["url"])
                    plan = plan_depuis_decouverte(dec)
                    if plan and not (actuel.get("plan") or {}).get("pieces"):
                        actuel["plan"] = plan
            nouveau = mod_profil.fusionner(actuel, modification)
            mod_profil.enregistrer(PROFIL_CHEMIN, nouveau)
            # Toute modification du profil peut changer le contenu d'une carte :
            # calendriers, sources de « La maison parle », capteurs du véhicule,
            # repères, horaires d'école… On recalcule une fois, systématiquement.
            # Les caches de pages sont vidés pour ne pas servir l'ancien réglage.
            AGENDA_PAGES.clear()
            ENERGIE_PAGES.clear()
            if (capteurs_energie(actuel) != capteurs_energie(nouveau)
                    or (actuel.get("energie") or {}) != (nouveau.get("energie") or {})):
                ENERGIE_CACHE["ts"] = 0.0     # les barres du dashboard suivront
            rafraichir_donnees(nouveau)
            publier(force=True, complet=True)  # les autres écrans voient le profil
            self._json(200, {"ok": True, "profil": nouveau})
        except mod_profil.ProfilInvalide as exc:
            self._json(400, {"ok": False, "erreur": str(exc)})
        except json.JSONDecodeError as exc:
            self._json(400, {"ok": False, "erreur": f"JSON invalide : {exc}"})
        except ValueError as exc:
            # corps vide / trop volumineux / Content-Length invalide
            self._json(400, {"ok": False, "erreur": str(exc)})
        except OSError as exc:
            print(f"[jwdb] profil non enregistré ({exc})", flush=True)
            self._json(500, {"ok": False, "erreur": "Impossible d'enregistrer le profil."})


def main(argv=None) -> int:
    global PROFIL_CHEMIN, CONFIG_CHEMIN, CODE_HASH, FOND_CHEMIN, SECRET, TOKEN_CHEMIN
    p = argparse.ArgumentParser(description="JWDB - Dashboard pour Home Assistant")
    p.add_argument("--url", default="", help="URL de Home Assistant (ou HA_URL)")
    p.add_argument("--token-file", default=None,
                   help="fichier contenant le jeton (défaut : ~/ha.token)")
    p.add_argument("--token-env", default="HA_TOKEN")
    p.add_argument("--config", default=str(RACINE / "config.json"),
                   help="fichier URL + jeton écrit par l'assistant (600)")
    p.add_argument("--port", type=int, default=9142)
    p.add_argument("--host", default="127.0.0.1")
    p.add_argument("--profil", default=str(RACINE / "profil.json"))
    p.add_argument("--sans-reseau", action="store_true",
                   help="servir le profil sans Home Assistant (démo)")
    args = p.parse_args(argv)

    PROFIL_CHEMIN = pathlib.Path(args.profil)
    CONFIG_CHEMIN = pathlib.Path(args.config)
    FOND_CHEMIN = PROFIL_CHEMIN.parent / "fond.jpg"
    token_path = pathlib.Path(args.token_file or "~/ha.token").expanduser()
    # Ne mettre à jour le fichier jeton que s'il a été explicitement demandé :
    # une instance de test sans --token-file ne doit pas toucher ~/ha.token.
    TOKEN_CHEMIN = token_path if args.token_file else None
    config = lire_config(CONFIG_CHEMIN)
    SECRET = secret_sessions(CONFIG_CHEMIN)
    code_env = code_environ()
    if code_env:
        if not acces.code_acceptable(code_env):
            raise SystemExit("PANNEAU_CODE invalide : 4 caractères minimum, sans espace.")
        # Sel stable : les sessions survivent au redémarrage.
        CODE_HASH = acces.hacher_stable(code_env, SECRET)
    else:
        CODE_HASH = str(config.get("code") or "")
    definir_fuseau(str(config.get("fuseau") or os.environ.get("TZ") or ""))
    _charger_revoques()

    url = (args.url or os.environ.get("HA_URL", "") or str(config.get("url") or "")).strip().rstrip("/")
    token = os.environ.get(args.token_env, "").strip()
    if not token:
        if token_path.exists():
            token = token_path.read_text().strip()
    if not token:
        token = str(config.get("token") or "").strip()

    HA_CFG["url"] = url
    HA_CFG["token"] = token

    if args.sans_reseau:
        PRET["ok"] = True
    elif url and token:
        PRET["ok"] = True
        # annonce des changements si le commit a bougé depuis le dernier démarrage
        suivre_commit()
        demarrer_session(url, token)
        # premier chargement : attendre jusqu'à 20 s que la découverte arrive
        for _ in range(40):
            with VERROU:
                if ETAT["decouverte"] or ETAT["erreur"]:
                    break
            time.sleep(0.5)
        with VERROU:
            dec = ETAT["decouverte"]
        if dec and not PROFIL_CHEMIN.exists():
            profil = mod_profil.depuis_decouverte(dec, url)
            plan = plan_depuis_decouverte(dec)
            if plan:
                profil["plan"] = plan
            mod_profil.enregistrer(PROFIL_CHEMIN, profil)
            publier(force=True, complet=True)

    # photos des thèmes préchargées dans le dossier photos de l'écran de veille
    try:
        precharger_photos_des_themes()
    except Exception:  # noqa: BLE001 - ne jamais empêcher le démarrage
        pass

    # surveillance des nouvelles versions : pastille sur la roue des réglages
    threading.Thread(target=surveiller_maj, daemon=True, name="maj").start()

    srv = Serveur((args.host, args.port), Handler)
    if PRET["ok"]:
        print(f"JWDB {VERSION} : http://{args.host}:{args.port}/  (profil {PROFIL_CHEMIN})")
    else:
        print(f"JWDB {VERSION} - assistant : http://{args.host}:{args.port}/  (aucune configuration)")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        arreter_session()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
