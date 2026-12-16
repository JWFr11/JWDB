#!/usr/bin/env python3
"""Importe un panneau mural existant dans un profil.

Lit `plan.json`, `layout.json` et `reglages.json` d'un panneau (par exemple
`~/sites/wall-dashboard/`) et écrit un `profil.json` schema 5 : la scène, les
emplacements, le plan, le thème et les cartes actives.

    ./importer.py --depuis ~/sites/wall-dashboard --sortie profil-maison.json

Ne modifie rien dans le panneau source : lecture seule.
"""

from __future__ import annotations

import argparse
import json
import pathlib

import profil as P

# La composition du panneau mural de référence : 4 cartes à gauche,
# l'accueil et le plan à droite.
EMPLACEMENTS_PANNEAU = {
    "gauche1": "energie",
    "gauche2": "agenda",
    "gauche3": "ecole",
    "gauche4": "maison",
    "accueil": "accueil",
    "plan": "plan",
}
ACTIVES_PANNEAU = ["accueil", "plan", "energie", "agenda", "ecole", "maison"]


def lire_json(chemin: pathlib.Path) -> dict:
    try:
        return json.loads(chemin.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise SystemExit(f"Fichier introuvable : {chemin}")
    except json.JSONDecodeError as exc:
        raise SystemExit(f"JSON invalide dans {chemin} : {exc}")


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description="Importer un panneau mural dans un profil")
    p.add_argument("--depuis", default="~/sites/wall-dashboard", help="dossier du panneau")
    p.add_argument("--sortie", default="profil-importe.json", help="profil à écrire")
    p.add_argument("--nom", default="Ma maison")
    p.add_argument("--url", default="")
    args = p.parse_args(argv)

    src = pathlib.Path(args.depuis).expanduser()
    plan = lire_json(src / "plan.json")
    layout = lire_json(src / "layout.json")
    reglages = lire_json(src / "reglages.json")
    # panel_map.json porte les calendriers de l'agenda et l'emploi du temps des enfants
    panel_map = {}
    if (src / "panel_map.json").exists():
        panel_map = lire_json(src / "panel_map.json")

    profil = P.profil_vierge(args.nom, args.url)

    # le plan tel quel : mêmes pièces, mêmes coordonnées, mêmes lampes
    profil["plan"] = {
        "grille": plan.get("grille", 10),
        "texte": plan.get("texte", 1.0),
        "pieces": plan.get("pieces", []),
    }

    # la scène : poids des colonnes et des cartes
    profil["layout"] = {
        "cols": [float(x) for x in layout.get("cols", P.LAYOUT_DEFAUT["cols"])],
        "rows": [float(x) for x in layout.get("rows", P.LAYOUT_DEFAUT["rows"])],
        "rows_droite": [
            float(x) for x in layout.get("rows_droite", P.LAYOUT_DEFAUT["rows_droite"])
        ],
    }

    # l'apparence : « luminosite » du panneau = voile de nuit en pourcentage
    profil["theme"].update(
        {
            "police": reglages.get("police", "Segoe UI"),
            "taille": float(reglages.get("taille", 1.0)),
            "accent": reglages.get("accent", "#ffb861"),
            "fond": float(reglages.get("fond", 0.78)),
            "voile": round(float(reglages.get("luminosite", 0)) / 100, 2),
            "noel": bool(reglages.get("noel", False)),
        }
    )

    profil["emplacements"] = dict(EMPLACEMENTS_PANNEAU)
    profil["pages"] = P.pages_depuis_scene(profil["layout"], profil["emplacements"])
    profil["agendas"] = panel_map.get("agendas", [])
    profil["enfants"] = panel_map.get("enfants", {})
    profil["cartes"] = {
        cid: {"actif": cid in ACTIVES_PANNEAU, "options": {}} for cid in P.ORDRE_PREFERE
    }
    profil["ordre"] = ACTIVES_PANNEAU + [
        cid for cid in P.ORDRE_PREFERE if cid not in ACTIVES_PANNEAU
    ]

    P.enregistrer(args.sortie, profil)

    print(f"Profil écrit : {args.sortie}")
    print(f"  {len(profil['plan']['pieces'])} pièces, "
          f"{sum(len(x.get('lampes') or []) for x in profil['plan']['pieces'])} lampes")
    print(f"  scène : colonnes {profil['layout']['cols']}, "
          f"droite {profil['layout']['rows_droite']}")
    print(f"  thème : {profil['theme']['police']} {int(profil['theme']['taille']*100)} %, "
          f"voile {int(profil['theme']['voile']*100)} %")
    print(f"  cartes actives : {', '.join(ACTIVES_PANNEAU)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
