"""Code d'accès optionnel du panneau.

Aucune dépendance à Home Assistant ni au serveur : module pur, testable.

Le code n'est jamais stocké en clair : on garde un hachage PBKDF2 avec un sel
(aléatoire, propre à chaque code) dans `config.json`. Le cookie de session est un HMAC du secret de démarrage et de
l'empreinte du code : changer le code ou redémarrer invalide les sessions.
"""

from __future__ import annotations

import hashlib
import hmac
import secrets

ITERATIONS = 200_000
DUREE_COOKIE = 30 * 24 * 3600   # 30 jours


def hacher(code: str) -> str:
    """Empreinte PBKDF2 d'un code, ou "" si le code est vide."""
    code = (code or "").strip()
    if not code:
        return ""
    sel = secrets.token_hex(16)
    h = hashlib.pbkdf2_hmac(
        "sha256", code.encode("utf-8"), bytes.fromhex(sel), ITERATIONS
    ).hex()
    return f"pbkdf2${ITERATIONS}${sel}${h}"


def verifier(code: str, empreinte: str) -> bool:
    """Compare un code saisi à une empreinte stockée, en temps constant."""
    if not code or not empreinte:
        return False
    try:
        algo, iterations, sel, attendu = empreinte.split("$", 3)
        if algo != "pbkdf2":
            return False
        calcule = hashlib.pbkdf2_hmac(
            "sha256",
            code.strip().encode("utf-8"),
            bytes.fromhex(sel),
            int(iterations),
        ).hex()
    except (TypeError, ValueError):
        return False
    return hmac.compare_digest(calcule, attendu)


def jeton(secret: str, empreinte: str) -> str:
    """Valeur du cookie : liée au secret de démarrage et à l'empreinte du code."""
    message = f"jwdb:{empreinte or 'sans-code'}".encode("utf-8")
    return hmac.new(secret.encode("utf-8"), message, hashlib.sha256).hexdigest()


def jeton_valide(valeur: str, secret: str, empreinte: str) -> bool:
    if not valeur:
        return False
    return hmac.compare_digest(valeur, jeton(secret, empreinte))


def code_acceptable(code: str) -> bool:
    """Au moins 4 caractères, sans espace : un code court reste mémorisable."""
    c = (code or "").strip()
    return len(c) >= 4 and not any(ch.isspace() for ch in c)
