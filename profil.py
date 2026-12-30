#!/usr/bin/env python3
"""Profil d'une installation : ce que la maison affiche, et où.

Un seul fichier `profil.json` décrit le panneau d'un foyer. Il est fait pour
survivre aux mises à jour :

  · `schema` permet de migrer un ancien profil sans le casser ;
  · les clés inconnues sont PRÉSERVÉES à l'enregistrement (un client ancien ne
    doit pas effacer un réglage ajouté par une version récente) ;
  · le jeton HA n'y est jamais : il vit dans `config.json`, le fichier jeton
    ou l'environnement, jamais dans le profil.

Aucune dépendance à Home Assistant ici : module pur, testable.
"""

from __future__ import annotations

import json
import os
import pathlib
import re
import tempfile
from copy import deepcopy

SCHEMA = 5
TAILLE_MAX = 128 * 1024

# Grille de cartes : 20 × 20 cellules par page. 20 colonnes pour retrouver
# exactement les 35 % / 25 % de la scène historique.
GRILLE = 20
PAGES = ("dashboard", "energie", "agenda", "bourse", "cameras")
RE_PAGE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,23}$")
NOMS_PAGES_DEFAUT = {
    "dashboard": "Dashboard",
    "energie": "Énergie",
    "agenda": "Agenda",
    "cameras": "Caméras",
    "bourse": "Finance",
}

# Disposition par défaut des pages secondaires (le dashboard vient de la scène).
PAGES_DEFAUT = {
    "dashboard": [
        {"id": "energie", "x": 0, "y": 0, "w": 7, "h": 5},
        {"id": "agenda", "x": 0, "y": 5, "w": 7, "h": 5},
        {"id": "ecole", "x": 0, "y": 10, "w": 7, "h": 5},
        {"id": "maison", "x": 0, "y": 15, "w": 7, "h": 5},
        {"id": "accueil", "x": 7, "y": 0, "w": 13, "h": 5},
        {"id": "plan", "x": 7, "y": 5, "w": 13, "h": 15},
    ],
    "energie": [
        {"id": "courbe", "x": 0, "y": 0, "w": 13, "h": 20},
        {"id": "bilan", "x": 13, "y": 0, "w": 7, "h": 10},
    ],
    "agenda": [
        {"id": "semaine", "x": 0, "y": 0, "w": 13, "h": 20},
        {"id": "devoirs_page", "x": 13, "y": 10, "w": 7, "h": 10},
    ],
    "cameras": [],
    "bourse": [
        {"id": "bourse", "x": 0, "y": 0, "w": 13, "h": 20},
    ],
}

# La scène du panneau : deux colonnes, quatre cartes à gauche, accueil + plan à droite.
# Les valeurs sont des POIDS (pas des pourcentages) : la grille normalise.
LAYOUT_DEFAUT = {
    "cols": [0.35, 0.65],
    "rows": [0.25, 0.25, 0.25, 0.25],
    "rows_droite": [0.23, 0.77],
}

SLOTS = ("gauche1", "gauche2", "gauche3", "gauche4", "accueil", "plan")
EMPLACEMENTS_DEFAUT = {slot: None for slot in SLOTS}

# Le plan de la maison : canevas 1600 × 900, pièces en unités de canevas.
PLAN_DEFAUT = {"grille": 10, "texte": 1.8, "pieces": []}

# Tarifs et plage heures creuses : valeurs par défaut d'une installation neuve.
ENERGIE_DEFAUT = {
    "abonnement_jour": 0.0,
    "prix_injection": 0.0,
    "prix_kwh": 0.0,
    "prix_hc": 0.0,
    "prix_hp": 0.0,
    "hc_debut": 22,
    "hc_fin": 6,
    # Deuxième plage facultative (ex. 12 h - 14 h) ; None = désactivée.
    "hc2_debut": None,
    "hc2_fin": None,
}

# L'ordre de préférence à la première installation : les cartes les plus
# utiles d'abord. Toute carte absente de cette liste passe à la fin.
ORDRE_PREFERE = [
    "accueil",
    "plan",
    "energie",
    "agenda",
    "ecole",
    "maison",
    "lampes",
    "vehicule",
    "cameras",
    "prises",
]

THEME_DEFAUT = {
    "accent": "#5FD6C1",
    "fond": 1.0,
    "fond_couleur": "#121416",
    "fond_alpha": 1.0,
    "carte_couleur": "#191C1F",
    "image": "",
    "fond_theme": True,          # fond d'écran fourni par un thème préinstallé (False = fond uni)
    "ombre": 0.0,
    "ombre_durete": 0.4,
    "ombre_etale": 0.0,
    "ombre_decalage": 0.4,
    "ombre_decalage_x": 0.0,
    "police": "Segoe UI",
    "taille": 1.0,
    "voile": 0,
    "voile_couleur": "#000000",
    "bandeau": "haut",
    "styles": {},
    "themes": {},
    "theme_actif": "",
    "socle": {},
    "noel": False,
    "matrix": False,
    "nuit_auto": False,
    "nuit_debut": "22:00",
    "nuit_fin": "07:00",
    "nuit_voile": 0.5,
}


ECRAN_DEFAUT = {
    "type": "aucun",              # aucun | matrix | horloge | photos
    "delai": 120,                 # secondes sans activité avant l'écran de veille
    "photos_dossier": "",         # dossier lisible sur le serveur (lecture seule)
    "photos_duree": 12.0,         # secondes par photo
    "photos_transition": 1.6,     # secondes de fondu entre deux photos
    "photos_aleatoire": True,
    "photos_cadrage": "ajuster",  # ajuster (bandes noires) | remplir (cover si même sens, sinon côtés flous) | flou (toujours photo entière + côtés flous)
    "conso_entite": "",           # entité (W) de l'horloge ; vide = capteur de conso de la page Énergie
}
CADRAGES = ("ajuster", "remplir", "flou")


class ProfilInvalide(ValueError):
    pass


def profil_vierge(nom: str = "Ma maison", url: str = "") -> dict:
    return {
        "schema": SCHEMA,
        "maison": {"nom": nom, "url": url},
        "theme": deepcopy(THEME_DEFAUT),
        "layout": deepcopy(LAYOUT_DEFAUT),
        "emplacements": deepcopy(EMPLACEMENTS_DEFAUT),
        "pages": deepcopy(PAGES_DEFAUT),
        "noms_pages": deepcopy(NOMS_PAGES_DEFAUT),
        "ordre_pages": list(PAGES),
        "ordre": [],
        "cartes": {},
        "plan": deepcopy(PLAN_DEFAUT),
        "agendas": [],
        "enfants": {},
        "energie": deepcopy(ENERGIE_DEFAUT),
        "ecran": deepcopy(ECRAN_DEFAUT),
        "bourse_page": True,          # la page Bourse (nom affiché « Finance ») est livrée avec le profil neuf
        "bourse_finance": True,       # renommage « Bourse » → « Finance » déjà appliqué
        "pages_supprimees": [],       # pages de base retirées par l'utilisateur
        "cameras_ignorees": [],       # caméras retirées à la main de la page Caméras
    }


def pages_depuis_scene(layout: dict, emplacements: dict) -> dict:
    """Scène historique (deux colonnes + poids) → grille 20 × 20 de cartes.

    Les poids deviennent des cellules au plus juste : 35 % → 7/20, 25 % → 5/20.
    L'accueil garde sa hauteur relative (23 % → 5/20).
    """
    cols = layout.get("cols") or LAYOUT_DEFAUT["cols"]
    rows = layout.get("rows") or LAYOUT_DEFAUT["rows"]
    droite = layout.get("rows_droite") or LAYOUT_DEFAUT["rows_droite"]
    total_c = sum(cols) or 1
    g = max(1, min(GRILLE - 1, round(cols[0] / total_c * GRILLE)))

    total_r = sum(rows) or 1
    hauteurs = [max(1, round(r / total_r * GRILLE)) for r in rows]
    while sum(hauteurs) > GRILLE:
        i = hauteurs.index(max(hauteurs))
        hauteurs[i] -= 1
    while sum(hauteurs) < GRILLE:
        i = hauteurs.index(min(hauteurs))
        hauteurs[i] += 1

    total_d = sum(droite) or 1
    h_acc = max(1, min(GRILLE - 1, round(droite[0] / total_d * GRILLE)))

    cartes = []
    y = 0
    for slot, h in zip(("gauche1", "gauche2", "gauche3", "gauche4"), hauteurs):
        cid = emplacements.get(slot)
        if cid:
            cartes.append({"id": cid, "x": 0, "y": y, "w": g, "h": h})
        y += h
    acc = emplacements.get("accueil")
    if acc:
        cartes.append({"id": acc, "x": g, "y": 0, "w": GRILLE - g, "h": h_acc})
    plan = emplacements.get("plan")
    if plan:
        cartes.append({"id": plan, "x": g, "y": h_acc, "w": GRILLE - g, "h": GRILLE - h_acc})

    pages = {nom: deepcopy(cartes_defaut) for nom, cartes_defaut in PAGES_DEFAUT.items()}
    pages["dashboard"] = cartes
    return pages


def _emplacements_depuis_ordre(ordre: list[str]) -> dict:
    """Répartit les cartes actives : 4 à gauche, l'accueil et le plan à droite."""
    e = deepcopy(EMPLACEMENTS_DEFAUT)
    gauche = [c for c in ordre if c not in ("accueil", "plan")][:4]
    for slot, cid in zip(("gauche1", "gauche2", "gauche3", "gauche4"), gauche):
        e[slot] = cid
    if "accueil" in ordre:
        e["accueil"] = "accueil"
    if "plan" in ordre:
        e["plan"] = "plan"
    return e


def depuis_decouverte(decouverte: dict, url: str = "") -> dict:
    """Profil initial : active seulement les cartes qui ont un emplacement.

    Le dashboard a quatre emplacements à gauche, plus accueil et plan quand
    ils existent. Activer une carte de plus la rendrait invisible : les autres
    restent proposées, décochées, dans les réglages.
    """
    nom = (decouverte.get("home_assistant") or {}).get("nom") or "Ma maison"
    p = profil_vierge(nom, url)
    possibles = {
        c["id"]: c
        for c in decouverte.get("cartes", [])
        if c["statut"] != "non"
        # la carte École ne s'active que si un calendrier scolaire est identifié :
        # sinon elle resterait vide et sans réglage évident
        and not (c["id"] == "ecole" and c["statut"] != "ok")
    }
    max_actives = 4 + (1 if "accueil" in possibles else 0) + (1 if "plan" in possibles else 0)
    for cid in ORDRE_PREFERE:
        if cid in possibles:
            # La carte École ne s'active qu'une fois les enfants réglés : au
            # premier lancement ils ne le sont pas, elle resterait vide ou
            # afficherait des prénoms bruts. Elle reste proposée, décochée.
            actif = cid != "ecole" and len(p["ordre"]) < max_actives
            p["cartes"][cid] = {"actif": actif, "options": {}}
            if actif:
                p["ordre"].append(cid)
            if cid == "agenda":
                # « Agenda » naît sans calendrier coché : l'utilisateur choisit
                # les siens dans Réglages → Cartes → Agenda. Sans ces deux listes
                # vides, le repli de `calendriers_utiles()` prendrait tout (Pronote
                # compris) et noierait la carte dès la première ouverture.
                p["cartes"][cid]["options"] = {
                    "calendriers": [],
                    "calendriers_calendrier": [],
                }
    # les cartes possibles mais inconnues de la liste de préférence
    for cid in possibles:
        if cid not in p["cartes"]:
            p["cartes"][cid] = {"actif": False, "options": {}}
            p["ordre"].append(cid)
    p["emplacements"] = _emplacements_depuis_ordre(p["ordre"])
    p["pages"] = pages_depuis_scene(p["layout"], p["emplacements"])
    return p


def _valider_pieces_plan(pieces, contexte: str = "plan.pieces") -> None:
    if not isinstance(pieces, list):
        raise ProfilInvalide(f"{contexte} doit être une liste")
    cles_pieces: set[str] = set()
    for piece in pieces:
        if not isinstance(piece, dict):
            raise ProfilInvalide(f"{contexte} : pièce invalide")
        for cle in ("cle", "nom"):
            if not isinstance(piece.get(cle), str):
                raise ProfilInvalide(f"{contexte} : pièce {cle} manquant")
        if piece["cle"] in cles_pieces:
            raise ProfilInvalide(f"pièce en double : {piece['cle']}")
        cles_pieces.add(piece["cle"])
        for cle in ("x", "y", "w", "h"):
            if not isinstance(piece.get(cle), (int, float)):
                raise ProfilInvalide(f"pièce {piece.get('cle')} : {cle} non numérique")
        for cle in ("temperature", "humidite"):
            if cle in piece and not isinstance(piece[cle], str):
                raise ProfilInvalide(f"pièce {piece.get('cle')} : {cle} doit être une chaîne")
        if "lampes" in piece and (
            not isinstance(piece["lampes"], list)
            or not all(isinstance(eid, str) for eid in piece["lampes"])
        ):
            raise ProfilInvalide(f"pièce {piece.get('cle')} : lampes doit être une liste d'entités")
        lp = piece.get("lampes_pos")
        if lp is not None:
            if not isinstance(lp, list):
                raise ProfilInvalide(f"pièce {piece.get('cle')} : lampes_pos doit être une liste")
            for pos in lp:
                if (
                    not isinstance(pos, list)
                    or len(pos) != 2
                    or not all(isinstance(v, (int, float)) for v in pos)
                ):
                    raise ProfilInvalide(f"pièce {piece.get('cle')} : lampes_pos doit contenir [x, y]")
        tp = piece.get("textes_pos")
        if tp is not None:
            if not isinstance(tp, dict):
                raise ProfilInvalide(f"pièce {piece.get('cle')} : textes_pos doit être un objet")
            for nom_texte, pos in tp.items():
                if nom_texte not in ("nom", "temp", "hum", "note"):
                    raise ProfilInvalide(f"textes_pos : clé inconnue {nom_texte}")
                if (
                    not isinstance(pos, list)
                    or len(pos) != 2
                    or not all(isinstance(v, (int, float)) for v in pos)
                ):
                    raise ProfilInvalide(f"pièce {piece.get('cle')} : textes_pos invalide")
        angles = piece.get("angles")
        if angles is not None:
            if not isinstance(angles, dict):
                raise ProfilInvalide(f"pièce {piece.get('cle')} : angles doit être un objet")
            for coin, coupe in angles.items():
                if coin not in ("tl", "tr", "br", "bl"):
                    raise ProfilInvalide(f"pièce {piece.get('cle')} : angle inconnu ({coin})")
                if (
                    not isinstance(coupe, list)
                    or len(coupe) != 2
                    or not all(
                        isinstance(v, (int, float))
                        and not isinstance(v, bool)
                        and 0 <= v <= max(piece.get("w", 0), piece.get("h", 0))
                        for v in coupe
                    )
                ):
                    raise ProfilInvalide(f"pièce {piece.get('cle')} : angle {coin} invalide")


def _valider(profil: dict) -> None:
    if not isinstance(profil, dict):
        raise ProfilInvalide("le profil doit être un objet JSON")
    if not isinstance(profil.get("schema"), int):
        raise ProfilInvalide("schema manquant ou non entier")
    if profil["schema"] > SCHEMA:
        raise ProfilInvalide(
            f"profil écrit par une version plus récente (schema {profil['schema']} > {SCHEMA})"
        )
    maison = profil.get("maison")
    if not isinstance(maison, dict) or not isinstance(maison.get("nom"), str):
        raise ProfilInvalide("maison.nom manquant")
    cartes = profil.get("cartes")
    if not isinstance(cartes, dict):
        raise ProfilInvalide("cartes doit être un objet")
    for cid, c in cartes.items():
        if not isinstance(cid, str) or not cid:
            raise ProfilInvalide("identifiant de carte invalide")
        if not isinstance(c, dict) or not isinstance(c.get("actif"), bool):
            raise ProfilInvalide(f"carte {cid} : 'actif' doit être un booléen")
        options = c.get("options")
        if options is not None and not isinstance(options, dict):
            raise ProfilInvalide(f"carte {cid} : 'options' doit être un objet")
    ordre = profil.get("ordre")
    if not isinstance(ordre, list) or not all(isinstance(x, str) for x in ordre):
        raise ProfilInvalide("ordre doit être une liste d'identifiants")
    theme = profil.get("theme")
    if not isinstance(theme, dict):
        raise ProfilInvalide("theme doit être un objet")
    for cle in ("fond", "fond_alpha", "voile", "nuit_voile", "ombre",
                "ombre_durete", "ombre_etale"):
        if cle in theme:
            v = theme[cle]
            if isinstance(v, bool) or not isinstance(v, (int, float)) or not (0 <= float(v) <= 1):
                raise ProfilInvalide(f"theme.{cle} doit être un nombre entre 0 et 1")
    for cle in ("ombre_decalage", "ombre_decalage_x"):
        if cle in theme:
            v = theme[cle]
            if isinstance(v, bool) or not isinstance(v, (int, float)) or not (-1 <= float(v) <= 1):
                raise ProfilInvalide(f"theme.{cle} doit être un nombre entre -1 et 1")
    for cle in ("fond_couleur", "voile_couleur", "carte_couleur"):
        if cle in theme and not re.fullmatch(
            r"#(?:[0-9a-fA-F]{3}|[0-9a-fA-F]{6})", str(theme[cle])
        ):
            raise ProfilInvalide(f"theme.{cle} doit être une couleur #rgb ou #rrggbb")
    if "image" in theme and not isinstance(theme["image"], str):
        raise ProfilInvalide("theme.image doit être une chaîne")
    if "nuit_auto" in theme and not isinstance(theme["nuit_auto"], bool):
        raise ProfilInvalide("theme.nuit_auto doit être un booléen")
    if "noel" in theme and not isinstance(theme["noel"], bool):
        raise ProfilInvalide("theme.noel doit être un booléen")
    if "matrix" in theme and not isinstance(theme["matrix"], bool):
        raise ProfilInvalide("theme.matrix doit être un booléen")
    if "fond_theme" in theme and not isinstance(theme["fond_theme"], bool):
        raise ProfilInvalide("theme.fond_theme doit être un booléen")
    if "taille" in theme:
        v = theme["taille"]
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not (0.5 <= float(v) <= 3.0):
            raise ProfilInvalide("theme.taille doit être un nombre entre 0,5 et 3")
    for cle in ("police", "theme_actif"):
        if cle in theme and not isinstance(theme[cle], str):
            raise ProfilInvalide(f"theme.{cle} doit être une chaîne")
    if "bandeau" in theme and theme["bandeau"] not in ("haut", "bas"):
        raise ProfilInvalide("theme.bandeau doit valoir 'haut' ou 'bas'")
    if "accent" in theme and not re.fullmatch(r"#(?:[0-9a-fA-F]{3}|[0-9a-fA-F]{6})", str(theme["accent"])):
        raise ProfilInvalide("theme.accent doit être une couleur #rgb ou #rrggbb")
    for cle in ("styles", "themes", "socle"):
        if cle in theme and not isinstance(theme[cle], dict):
            raise ProfilInvalide(f"theme.{cle} doit être un objet")
    # socle : valeurs de base (neutres et rayon) que les thèmes préinstallés changent
    if isinstance(theme.get("socle"), dict):
        for cle, v in theme["socle"].items():
            if cle in ("texte", "doux", "trait", "bord-champ", "sur-accent", "ok", "alerte"):
                if not re.fullmatch(r"#(?:[0-9a-fA-F]{3}|[0-9a-fA-F]{6})", str(v)):
                    raise ProfilInvalide(f"theme.socle.{cle} doit être une couleur #rgb ou #rrggbb")
            elif cle in ("rayon", "rayon-pages"):
                if not isinstance(v, str) or not re.fullmatch(r"\d{1,3}px", v):
                    raise ProfilInvalide(f"theme.socle.{cle} doit être une longueur en px")
            else:
                raise ProfilInvalide(f"theme.socle.{cle} : clé inconnue")
    for cle in ("nuit_debut", "nuit_fin"):
        if cle in theme and not re.fullmatch(r"([01]?\d|2[0-3]):[0-5]\d", str(theme[cle])):
            raise ProfilInvalide(f"theme.{cle} doit être une heure HH:MM")
    energie = profil.get("energie", {})
    if not isinstance(energie, dict):
        raise ProfilInvalide("energie doit être un objet")
    for cle in ("abonnement_jour", "prix_injection", "prix_kwh", "prix_hc", "prix_hp"):
        if cle in energie:
            v = energie[cle]
            if isinstance(v, bool) or not isinstance(v, (int, float)) or float(v) < 0:
                raise ProfilInvalide(f"energie.{cle} doit être un nombre positif")
    for cle in ("hc_debut", "hc_fin", "hc2_debut", "hc2_fin"):
        if cle in energie:
            v = energie[cle]
            if v is None:
                continue
            if isinstance(v, bool) or not isinstance(v, int) or not (0 <= v <= 23):
                raise ProfilInvalide(f"energie.{cle} doit être une heure entière entre 0 et 23")

    layout = profil.get("layout")
    if not isinstance(layout, dict):
        raise ProfilInvalide("layout manquant")
    for cle, longueur in (("cols", 2), ("rows", 4), ("rows_droite", 2)):
        valeurs = layout.get(cle)
        if not isinstance(valeurs, list) or len(valeurs) != longueur:
            raise ProfilInvalide(f"layout.{cle} doit contenir {longueur} valeurs")
        for v in valeurs:
            if not isinstance(v, (int, float)) or not (0.1 <= float(v) <= 3.0):
                raise ProfilInvalide(f"layout.{cle} : poids hors bornes (0,1 à 3,0)")

    emplacements = profil.get("emplacements")
    if not isinstance(emplacements, dict):
        raise ProfilInvalide("emplacements manquant")
    for slot, cid in emplacements.items():
        if slot not in SLOTS:
            raise ProfilInvalide(f"emplacement inconnu : {slot}")
        if cid is not None and not isinstance(cid, str):
            raise ProfilInvalide(f"emplacement {slot} : identifiant invalide")

    plan = profil.get("plan")
    if not isinstance(plan, dict):
        raise ProfilInvalide("plan manquant")
    grille = plan.get("grille", 10)
    if isinstance(grille, bool) or not isinstance(grille, (int, float)) or not (1 <= float(grille) <= 100):
        raise ProfilInvalide("plan.grille doit être un nombre entre 1 et 100")
    texte = plan.get("texte", 1.0)
    if isinstance(texte, bool) or not isinstance(texte, (int, float)) or not (0.2 <= float(texte) <= 5.0):
        raise ProfilInvalide("plan.texte doit être un nombre entre 0,2 et 5")
    if "pieces" in plan:
        _valider_pieces_plan(plan["pieces"], "plan.pieces")
    etages = plan.get("etages")
    if etages is not None:
        if not isinstance(etages, list) or not etages:
            raise ProfilInvalide("plan.etages doit être une liste non vide")
        ids_etages: set[str] = set()
        for i, etage in enumerate(etages):
            if not isinstance(etage, dict):
                raise ProfilInvalide(f"plan.etages[{i}] invalide")
            eid = etage.get("id")
            if not isinstance(eid, str) or not eid:
                raise ProfilInvalide(f"plan.etages[{i}].id manquant")
            if eid in ids_etages:
                raise ProfilInvalide(f"étage en double : {eid}")
            ids_etages.add(eid)
            if not isinstance(etage.get("nom"), str) or not etage["nom"].strip():
                raise ProfilInvalide(f"plan.etages[{i}].nom manquant")
            _valider_pieces_plan(etage.get("pieces"), f"plan.etages[{i}].pieces")
        actif = plan.get("actif")
        if actif is not None and (not isinstance(actif, str) or actif not in ids_etages):
            raise ProfilInvalide("plan.actif doit désigner un étage existant")
    elif "pieces" not in plan:
        raise ProfilInvalide("plan.pieces doit être une liste")
    if plan.get("mode") not in (None, "selection", "tous"):
        raise ProfilInvalide("plan.mode invalide")

    pages = profil.get("pages")
    if not isinstance(pages, dict):
        raise ProfilInvalide("pages manquant")
    for nom, cartes in pages.items():
        if not isinstance(nom, str) or not RE_PAGE.match(nom):
            raise ProfilInvalide(f"page invalide : {nom}")
        if not isinstance(cartes, list):
            raise ProfilInvalide(f"pages.{nom} doit être une liste")
        vus = set()
        for c in cartes:
            if not isinstance(c, dict) or not isinstance(c.get("id"), str) or not c["id"]:
                raise ProfilInvalide(f"pages.{nom} : carte sans identifiant")
            if c["id"] in vus:
                raise ProfilInvalide(f"pages.{nom} : carte en double ({c['id']})")
            vus.add(c["id"])
            for cle in ("x", "y", "w", "h"):
                if not isinstance(c.get(cle), int) or isinstance(c.get(cle), bool) or c[cle] < 0:
                    raise ProfilInvalide(f"pages.{nom}.{c['id']} : {cle} invalide")
            if (
                c["w"] < 1
                or c["h"] < 1
                or c["x"] + c["w"] > GRILLE
                or c["y"] + c["h"] > GRILLE
            ):
                raise ProfilInvalide(f"pages.{nom}.{c['id']} : hors de la grille")
            titre = c.get("titre")
            if titre is not None and (not isinstance(titre, str) or len(titre) > 40):
                raise ProfilInvalide(f"pages.{nom}.{c['id']} : titre invalide")

    noms = profil.get("noms_pages", {})
    if not isinstance(noms, dict):
        raise ProfilInvalide("noms_pages doit être un objet")
    for nom, libelle in noms.items():
        if nom not in pages:
            raise ProfilInvalide(f"noms_pages : page inconnue ({nom})")
        if not isinstance(libelle, str) or not libelle.strip() or len(libelle) > 24:
            raise ProfilInvalide(f"noms_pages.{nom} invalide")

    ordre_pages = profil.get("ordre_pages")
    if ordre_pages is not None:
        if not isinstance(ordre_pages, list) or not all(
            isinstance(x, str) for x in ordre_pages
        ):
            raise ProfilInvalide("ordre_pages doit être une liste de pages")
        if len(set(ordre_pages)) != len(ordre_pages):
            raise ProfilInvalide("ordre_pages : doublon")
        for nom in ordre_pages:
            if not RE_PAGE.match(nom) or nom not in pages:
                raise ProfilInvalide(f"ordre_pages : page inconnue ({nom})")

    if "dashboard" not in pages:
        raise ProfilInvalide("page dashboard manquante")
    sup = profil.get("pages_supprimees", [])
    if not isinstance(sup, list):
        raise ProfilInvalide("pages_supprimees invalide")
    for nom in sup:
        if not isinstance(nom, str) or not RE_PAGE.match(nom) or nom == "dashboard":
            raise ProfilInvalide(f"page supprimée invalide : {nom}")
    ign = profil.get("cameras_ignorees", [])
    if not isinstance(ign, list) or not all(
        isinstance(x, str) and 0 < len(x) <= 128 for x in ign
    ):
        raise ProfilInvalide("cameras_ignorees invalide")

    agendas = profil.get("agendas", [])
    if not isinstance(agendas, list) or not all(isinstance(a, str) for a in agendas):
        raise ProfilInvalide("agendas doit être une liste d'entités")
    enfants = profil.get("enfants", {})
    if not isinstance(enfants, dict) or not all(
        isinstance(k, str) and isinstance(v, str) for k, v in enfants.items()
    ):
        raise ProfilInvalide("enfants doit associer un prénom à un calendrier")
    agenda = profil.get("agenda")
    if agenda is not None:
        if not isinstance(agenda, dict):
            raise ProfilInvalide("agenda doit être un objet")
        masquer = agenda.get("masquer")
        if masquer is not None and (
            not isinstance(masquer, list) or not all(isinstance(x, str) for x in masquer)
        ):
            raise ProfilInvalide("agenda.masquer doit être une liste de titres")

    ecran = profil.get("ecran")
    if ecran is not None:
        if not isinstance(ecran, dict):
            raise ProfilInvalide("ecran doit être un objet")
        if "type" in ecran and ecran["type"] not in ("aucun", "matrix", "matrix_accent", "horloge", "photos"):
            raise ProfilInvalide("ecran.type doit valoir aucun, matrix, matrix_accent, horloge ou photos")
        if "delai" in ecran:
            v = ecran["delai"]
            if isinstance(v, bool) or not isinstance(v, (int, float)) or not (5 <= float(v) <= 7200):
                raise ProfilInvalide("ecran.delai doit être un nombre de secondes entre 5 et 7200")
        if "photos_duree" in ecran:
            v = ecran["photos_duree"]
            if isinstance(v, bool) or not isinstance(v, (int, float)) or not (3 <= float(v) <= 600):
                raise ProfilInvalide("ecran.photos_duree doit être un nombre de secondes entre 3 et 600")
        if "photos_transition" in ecran:
            v = ecran["photos_transition"]
            if isinstance(v, bool) or not isinstance(v, (int, float)) or not (0 <= float(v) <= 10):
                raise ProfilInvalide("ecran.photos_transition doit être un nombre entre 0 et 10")
        if "photos_aleatoire" in ecran and not isinstance(ecran["photos_aleatoire"], bool):
            raise ProfilInvalide("ecran.photos_aleatoire doit être un booléen")
        if "photos_cadrage" in ecran and ecran["photos_cadrage"] not in CADRAGES:
            raise ProfilInvalide("ecran.photos_cadrage doit valoir ajuster, remplir ou flou")
        if "photos_dossier" in ecran:
            v = ecran["photos_dossier"]
            if not isinstance(v, str) or len(v) > 500 or "\x00" in v:
                raise ProfilInvalide("ecran.photos_dossier invalide")
        if "conso_entite" in ecran:
            v = ecran["conso_entite"]
            if not isinstance(v, str) or len(v) > 200 or "\x00" in v:
                raise ProfilInvalide("ecran.conso_entite invalide")


def migrer(profil: dict) -> dict:
    """Met un profil à jour sans rien perdre. Idempotent."""
    p = deepcopy(profil)
    ancien = p.get("schema", 1)
    if not isinstance(ancien, int) or isinstance(ancien, bool):
        raise ProfilInvalide("schema manquant ou non entier")
    if ancien > SCHEMA:
        raise ProfilInvalide(
            f"profil écrit par une version plus récente (schema {ancien} > {SCHEMA})"
        )
    for cle in ("theme", "cartes", "pages", "layout", "emplacements", "plan", "energie"):
        if cle in p and not isinstance(p[cle], dict):
            raise ProfilInvalide(f"{cle} doit être un objet")
    if "ordre" in p and not isinstance(p["ordre"], list):
        raise ProfilInvalide("ordre doit être une liste")
    # Un renommage temporaire en « Panneau » est annulé : la page s'appelle
    # « Dashboard ».
    noms = p.get("noms_pages")
    if isinstance(noms, dict) and noms.get("dashboard") == "Panneau":
        noms["dashboard"] = "Dashboard"
    # Le plan est dessiné dans un viewBox de 1600 x 900 : à 1.0, le nom d'une
    # pièce faisait 6 px à l'écran. Les profils créés avant ce réglage passent à
    # 1.8 (une seule fois : la valeur choisie ensuite n'est jamais touchée).
    if isinstance(p.get("plan"), dict) and p["plan"].get("texte") == 1.0:
        p["plan"]["texte"] = 1.8
    p.setdefault("schema", SCHEMA)
    p.setdefault("maison", {"nom": "Ma maison", "url": ""})
    p.setdefault("theme", {})
    p.setdefault("ordre", [])
    p.setdefault("cartes", {})
    for cle, valeur in THEME_DEFAUT.items():
        p["theme"].setdefault(cle, deepcopy(valeur))
    p.setdefault("ecran", {})
    if not isinstance(p["ecran"], dict):
        p["ecran"] = {}
    for cle, valeur in ECRAN_DEFAUT.items():
        p["ecran"].setdefault(cle, deepcopy(valeur))
    # ancienne case à cocher photos_remplir (booléen) → mode de cadrage
    if "photos_remplir" in p["ecran"]:
        if not isinstance(p["ecran"].get("photos_cadrage"), str):
            p["ecran"]["photos_cadrage"] = "remplir" if p["ecran"]["photos_remplir"] else "ajuster"
        p["ecran"].pop("photos_remplir", None)
    # schema 1 → 2 : la scène (layout, emplacements, plan) apparaît
    if ancien < 2:
        p.setdefault("layout", deepcopy(LAYOUT_DEFAUT))
        p.setdefault("plan", deepcopy(PLAN_DEFAUT))
    p.setdefault("layout", deepcopy(LAYOUT_DEFAUT))
    p.setdefault("plan", deepcopy(PLAN_DEFAUT))
    p.setdefault("emplacements", _emplacements_depuis_ordre(p["ordre"]))
    # schema 2 → 3 : la scène devient une grille de cartes, page par page
    if ancien < 3:
        p["pages"] = pages_depuis_scene(p["layout"], p["emplacements"])
    p.setdefault("pages", deepcopy(PAGES_DEFAUT))
    sup = p.get("pages_supprimees")
    if not isinstance(sup, list):
        sup = []
    sup = [
        x for x in dict.fromkeys(sup)
        if isinstance(x, str) and RE_PAGE.match(x) and x != "dashboard"
    ]
    p["pages_supprimees"] = sup
    ign = p.get("cameras_ignorees")
    if not isinstance(ign, list):
        ign = []
    p["cameras_ignorees"] = [
        x for x in dict.fromkeys(ign) if isinstance(x, str) and 0 < len(x) <= 128
    ]
    # Une page de base retirée par l'utilisateur n'est pas recréée ici : seul le
    # dashboard reste toujours présent. Une page recréée (même identifiant)
    # disparaît de pages_supprimees côté fusionner().
    for nom in PAGES:
        if nom not in sup:
            p["pages"].setdefault(nom, deepcopy(PAGES_DEFAUT.get(nom, [])))
    for nom in sup:
        p["pages"].pop(nom, None)
    if "dashboard" not in p["pages"]:
        p["pages"]["dashboard"] = deepcopy(PAGES_DEFAUT["dashboard"])
    noms = p.get("noms_pages")
    if not isinstance(noms, dict):
        noms = {}
    for nom, defaut in NOMS_PAGES_DEFAUT.items():
        if nom not in sup and nom in p["pages"]:
            noms.setdefault(nom, defaut)
    for nom in p["pages"]:
        noms.setdefault(nom, NOMS_PAGES_DEFAUT.get(nom, nom.replace("-", " ").capitalize()))
    # Page « Bourse » → « Finance » (une seule fois : un nom choisi ensuite est gardé)
    if not p.get("bourse_finance"):
        if noms.get("bourse") == "Bourse":
            noms["bourse"] = "Finance"
        p["bourse_finance"] = True
    # Un nom ou un ordre qui vise une page retirée ferait refuser le profil.
    noms = {nom: libelle for nom, libelle in noms.items() if nom in p["pages"]}
    p["noms_pages"] = noms
    ordre_pages = p.get("ordre_pages")
    if not isinstance(ordre_pages, list):
        ordre_pages = []
    ordre_pages = [x for x in ordre_pages if isinstance(x, str) and x in p["pages"]]
    for nom in PAGES:
        if nom not in sup and nom in p["pages"] and nom not in ordre_pages:
            ordre_pages.append(nom)
    for nom in p["pages"]:
        if nom not in ordre_pages:
            ordre_pages.append(nom)
    p["ordre_pages"] = list(dict.fromkeys(ordre_pages))
    p.setdefault("agendas", [])
    p.setdefault("enfants", {})
    p.setdefault("energie", {})
    if not isinstance(p["energie"], dict):
        raise ProfilInvalide("energie doit être un objet")
    for cle, defaut in ENERGIE_DEFAUT.items():
        p["energie"].setdefault(cle, defaut)
    # schema 4 → 5 : plus de placement à la main dans les cartes : il décalait le
    # contenu par rapport à la marge commune et différait entre édition et visu
    if ancien < 5:
        for carte in p.get("cartes", {}).values():
            options = carte.get("options") if isinstance(carte, dict) else None
            if isinstance(options, dict):
                options.pop("positions", None)
    # Inter n'est plus livrée avec le panneau (police retirée) : tout réglage qui
    # la demande (thème, thème enregistré, style de rôle, texte d'une carte)
    # repasse sur Verdana, la police par défaut.
    def _sans_inter(obj):
        if isinstance(obj, dict):
            if obj.get("police") == "Inter":
                obj["police"] = "Verdana"
            for v in obj.values():
                _sans_inter(v)
        elif isinstance(obj, list):
            for v in obj:
                _sans_inter(v)
    _sans_inter(p.get("theme"))
    _sans_inter(p.get("cartes"))
    # Journée + Repères fusionnées en une seule carte « bilan » : chaque page
    # qui les portait reçoit une carte bilan à leur place (mêmes bords), avec le
    # titre de la Journée s'il y en avait un ; les options utiles de Repères
    # (direct, lignes, texte, typo) passent au bilan. La disposition interne
    # (positions) est abandonnée : le bilan a sa propre mise en page en colonnes.
    for page, liste in p["pages"].items():
        if not isinstance(liste, list):
            continue
        trouvees = [c for c in liste if isinstance(c, dict) and c.get("id") in ("journee", "reperes")]
        if not trouvees:
            continue
        autres = [c for c in liste if not any(c is t for t in trouvees)]
        deja = any(isinstance(c, dict) and c.get("id") == "bilan" for c in autres)
        if not deja:
            xs = [int(c.get("x", 0)) for c in trouvees]
            ys = [int(c.get("y", 0)) for c in trouvees]
            x2 = max(int(c.get("x", 0)) + int(c.get("w", 1)) for c in trouvees)
            y2 = max(int(c.get("y", 0)) + int(c.get("h", 1)) for c in trouvees)
            entree = {"id": "bilan", "x": min(xs), "y": min(ys), "w": x2 - min(xs), "h": y2 - min(ys)}
            for c in trouvees:
                if c.get("id") == "journee" and c.get("titre"):
                    entree["titre"] = c["titre"]
                    break
            autres.append(entree)
        p["pages"][page] = autres
    cartes_p = p.get("cartes")
    if isinstance(cartes_p, dict):
        j = cartes_p.pop("journee", None)
        r = cartes_p.pop("reperes", None)
        if (j or r) and "bilan" not in cartes_p:
            opts = {}
            if isinstance(r, dict) and isinstance(r.get("options"), dict):
                for k in ("direct", "lignes", "texte", "typo"):
                    if k in r["options"]:
                        opts[k] = deepcopy(r["options"][k])
            cartes_p["bilan"] = {"actif": True, "options": opts}
        if isinstance(p.get("ordre"), list):
            p["ordre"] = [x for x in p["ordre"] if x not in ("journee", "reperes")]
    # toute carte présente dans l'ordre mais absente de cartes devient inactive
    for cid in p["ordre"]:
        p["cartes"].setdefault(cid, {"actif": False, "options": {}})
    # Page « Bourse » : ajoutée par PAGES_DEFAUT ci-dessus ; on la place une
    # fois juste après Agenda (le marqueur garde l'ordre choisi ensuite par
    # l'utilisateur et ne recrée rien s'il supprime la page).
    if not p.get("bourse_page"):
        p["bourse_page"] = True
        ordre_pages = p["ordre_pages"]
        if "bourse" in ordre_pages:
            ordre_pages.remove("bourse")
        pos = ordre_pages.index("agenda") + 1 if "agenda" in ordre_pages else len(ordre_pages)
        ordre_pages.insert(pos, "bourse")
    p["schema"] = SCHEMA
    return p


def fusionner(base: dict, modification: dict) -> dict:
    """Applique une modification partielle en gardant tout ce qui n'est pas touché.

    Le client peut modifier `cartes`, `ordre`, `theme`, `pages`, `noms_pages`,
    `pages_supprimees`, `cameras_ignorees`, `ordre_pages`, `layout`, `emplacements`,
    `plan`, `agendas`, `enfants`, `energie` et `agenda.masquer`. `maison` et les clés
    inconnues restent telles quelles.
    """
    p = deepcopy(base)
    if "cartes" in modification:
        cartes = modification["cartes"]
        if not isinstance(cartes, dict):
            raise ProfilInvalide("cartes doit être un objet")
        for cid, c in cartes.items():
            if not isinstance(c, dict) or not isinstance(c.get("actif"), bool):
                raise ProfilInvalide(f"carte {cid} invalide")
            actuel = p["cartes"].setdefault(cid, {"actif": False, "options": {}})
            actuel["actif"] = c["actif"]
            if isinstance(c.get("options"), dict):
                # le panneau envoie les options complètes de la carte : on remplace, car un
                # update laissait collées les clés supprimées côté panneau (une police de
                # carte remise sur « police globale » revenait après Enregistrer)
                actuel["options"] = deepcopy(c["options"])
    if "ordre" in modification:
        ordre = modification["ordre"]
        if not isinstance(ordre, list) or not all(isinstance(x, str) for x in ordre):
            raise ProfilInvalide("ordre invalide")
        p["ordre"] = list(dict.fromkeys(ordre))  # doublons supprimés, ordre gardé
    if "theme" in modification:
        theme = modification["theme"]
        if not isinstance(theme, dict):
            raise ProfilInvalide("theme invalide")
        p["theme"].update(theme)
    if "pages" in modification:
        pages = modification["pages"]
        if not isinstance(pages, dict):
            raise ProfilInvalide("pages invalide")
        for nom, cartes in pages.items():
            if not isinstance(nom, str) or not RE_PAGE.match(nom):
                raise ProfilInvalide(f"page invalide : {nom}")
            if not isinstance(cartes, list):
                raise ProfilInvalide(f"pages.{nom} doit être une liste")
            p["pages"][nom] = deepcopy(cartes)
            # page recréée (même identifiant) : elle n'est plus supprimée
            if isinstance(p.get("pages_supprimees"), list):
                p["pages_supprimees"] = [x for x in p["pages_supprimees"] if x != nom]
    if "noms_pages" in modification:
        noms = modification["noms_pages"]
        if not isinstance(noms, dict):
            raise ProfilInvalide("noms_pages invalide")
        for nom, libelle in noms.items():
            if not isinstance(nom, str) or not RE_PAGE.match(nom) \
                    or not isinstance(libelle, str) or not libelle.strip():
                raise ProfilInvalide(f"noms_pages.{nom} invalide")
            p.setdefault("noms_pages", {})[nom] = libelle.strip()[:24]
    if "pages_supprimees" in modification:
        sup = modification["pages_supprimees"]
        if not isinstance(sup, list) or not all(isinstance(x, str) for x in sup):
            raise ProfilInvalide("pages_supprimees invalide")
        for nom in sup:
            if not RE_PAGE.match(nom):
                raise ProfilInvalide(f"page supprimée invalide : {nom}")
            if nom == "dashboard":
                raise ProfilInvalide("page de référence non supprimable : dashboard")
            p.get("pages", {}).pop(nom, None)
            p.get("noms_pages", {}).pop(nom, None)
            if isinstance(p.get("ordre_pages"), list):
                p["ordre_pages"] = [x for x in p["ordre_pages"] if x != nom]
            # Les pages de base ne sont pas recréées par migrer() : on garde la trace.
            if nom in PAGES:
                marqueurs = p.setdefault("pages_supprimees", [])
                if nom not in marqueurs:
                    marqueurs.append(nom)
    if "cameras_ignorees" in modification:
        ign = modification["cameras_ignorees"]
        if not isinstance(ign, list) or not all(isinstance(x, str) for x in ign):
            raise ProfilInvalide("cameras_ignorees invalide")
        p["cameras_ignorees"] = list(dict.fromkeys(
            x.strip()[:128] for x in ign if x.strip()
        ))[:500]
    if "ordre_pages" in modification:
        ordre = modification["ordre_pages"]
        if not isinstance(ordre, list) or not all(isinstance(x, str) for x in ordre):
            raise ProfilInvalide("ordre_pages invalide")
        for nom in ordre:
            if not RE_PAGE.match(nom):
                raise ProfilInvalide(f"ordre_pages : page invalide ({nom})")
        p["ordre_pages"] = [x for x in dict.fromkeys(ordre) if x in p.get("pages", {})]
    if "layout" in modification:
        lay = modification["layout"]
        if not isinstance(lay, dict):
            raise ProfilInvalide("layout invalide")
        for cle in ("cols", "rows", "rows_droite"):
            if cle in lay:
                if not isinstance(lay[cle], list):
                    raise ProfilInvalide(f"layout.{cle} invalide")
                p["layout"][cle] = [float(x) for x in lay[cle]]
    if "emplacements" in modification:
        emp = modification["emplacements"]
        if not isinstance(emp, dict):
            raise ProfilInvalide("emplacements invalides")
        for slot, cid in emp.items():
            if slot in SLOTS:
                p["emplacements"][slot] = cid
    if "plan" in modification:
        plan = modification["plan"]
        if not isinstance(plan, dict):
            raise ProfilInvalide("plan invalide")
        p["plan"].update(plan)
    if "agendas" in modification:
        if not isinstance(modification["agendas"], list):
            raise ProfilInvalide("agendas invalides")
        p["agendas"] = [str(a) for a in modification["agendas"]]
    if "enfants" in modification:
        if not isinstance(modification["enfants"], dict):
            raise ProfilInvalide("enfants invalides")
        p["enfants"] = {str(k): str(v) for k, v in modification["enfants"].items()}
    if "agenda" in modification:
        agenda = modification["agenda"]
        if not isinstance(agenda, dict):
            raise ProfilInvalide("agenda invalide")
        masquer = agenda.get("masquer")
        if masquer is not None and (
            not isinstance(masquer, list) or not all(isinstance(x, str) for x in masquer)
        ):
            raise ProfilInvalide("agenda.masquer doit être une liste de titres")
        p.setdefault("agenda", {})
        if not isinstance(p["agenda"], dict):
            raise ProfilInvalide("agenda invalide")
        if masquer is not None:
            p["agenda"]["masquer"] = list(masquer)
    if "ecran" in modification:
        ecran = modification["ecran"]
        if not isinstance(ecran, dict):
            raise ProfilInvalide("ecran invalide")
        p.setdefault("ecran", deepcopy(ECRAN_DEFAUT))
        if not isinstance(p["ecran"], dict):
            p["ecran"] = deepcopy(ECRAN_DEFAUT)
        for cle in ("type", "delai", "photos_dossier", "photos_duree", "photos_transition", "photos_aleatoire", "photos_cadrage", "conso_entite"):
            if cle in ecran:
                p["ecran"][cle] = deepcopy(ecran[cle])
    if "energie" in modification:
        en = modification["energie"]
        if not isinstance(en, dict):
            raise ProfilInvalide("energie invalide")
        p.setdefault("energie", {})
        if not isinstance(p["energie"], dict):
            raise ProfilInvalide("energie invalide")
        for cle in ("abonnement_jour", "prix_injection", "prix_kwh", "prix_hc", "prix_hp"):
            if cle in en:
                try:
                    p["energie"][cle] = max(0.0, float(en[cle]))
                except (TypeError, ValueError):
                    raise ProfilInvalide(f"energie.{cle} invalide")
        for cle in ("hc_debut", "hc_fin", "hc2_debut", "hc2_fin"):
            if cle in en:
                if en[cle] in (None, ""):
                    p["energie"][cle] = None
                    continue
                try:
                    p["energie"][cle] = max(0, min(23, int(en[cle])))
                except (TypeError, ValueError):
                    raise ProfilInvalide(f"energie.{cle} invalide")
    _valider(p)
    return p


def charger(chemin: str | pathlib.Path, creer: bool = True) -> dict:
    """Lit le profil, le migre, le valide.

    `creer=True` écrit un profil vierge s'il n'existe pas ; `creer=False` renvoie
    un profil vierge SANS écrire - indispensable quand un simple affichage lit le
    profil avant que la découverte ait pu le remplir (sinon le fichier vide créé
    par la lecture empêche la création depuis la découverte).
    """
    f = pathlib.Path(chemin)
    if not f.exists():
        if not creer:
            return profil_vierge()
        p = profil_vierge()
        enregistrer(f, p)
        return p
    if f.stat().st_size > TAILLE_MAX:
        raise ProfilInvalide("profil trop volumineux")
    try:
        brut = json.loads(f.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ProfilInvalide(f"JSON invalide : {exc}") from exc
    p = migrer(brut)
    _valider(p)
    return p


def enregistrer(chemin: str | pathlib.Path, profil: dict) -> None:
    """Écrit le profil de façon atomique : jamais de fichier à moitié écrit."""
    _valider(profil)
    texte = json.dumps(profil, ensure_ascii=False, indent=2)
    taille = len(texte.encode("utf-8"))
    if taille > TAILLE_MAX:
        raise ProfilInvalide(
            f"profil trop volumineux ({taille} octets, maximum {TAILLE_MAX})"
        )
    f = pathlib.Path(chemin)
    f.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(f.parent), prefix=".profil-", suffix=".json")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(texte)
            fh.write("\n")
        os.replace(tmp, f)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def cartes_actives(profil: dict) -> list[str]:
    """Identifiants actifs, dans l'ordre d'affichage."""
    actifs = {cid for cid, c in profil["cartes"].items() if c.get("actif")}
    ordre = [cid for cid in profil["ordre"] if cid in actifs]
    # une carte active absente de l'ordre passe à la fin plutôt que de disparaître
    return ordre + sorted(actifs - set(ordre))
