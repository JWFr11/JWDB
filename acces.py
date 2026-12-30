"""Code d'accès optionnel du panneau.

Aucune dépendance à Home Assistant ni au serveur : module pur, testable.

Le code n'est jamais stocké en clair : on garde un hachage PBKDF2 avec un sel
dans `config.json` (aléatoire, propre à chaque code). Le cookie de session est
un HMAC du secret conservé dans `config.json` et de l'empreinte du code :
changer le code invalide les sessions, un simple redémarrage non. Quand le code
vient de PANNEAU_CODE, le sel est dérivé du secret (`hacher_stable`) pour que
les sessions tiennent aussi au redémarrage.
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


def hacher_stable(code: str, cle: str) -> str:
    """Empreinte PBKDF2 dont le sel est tiré d'une clé conservée (le secret).

    `hacher()` tire un sel aléatoire à chaque appel : avec PANNEAU_CODE, le
    code de l'environnement était rehaché à chaque démarrage et toutes les
    sessions sautaient. Ici le sel ne dépend que du secret enregistré dans
    config.json : il ne change pas d'un démarrage à l'autre, ni si le code
    change (l'empreinte, elle, change).
    """
    code = (code or "").strip()
    if not code:
        return ""
    sel = hmac.new(cle.encode("utf-8"), b"jwdb:code-env", hashlib.sha256).hexdigest()[:32]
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


def jeton_session(secret: str, empreinte: str, identifiant: str) -> str:
    """Cookie d'une session nommée : l'identifiant permet de la révoquer seule.

    L'ancien cookie (HMAC seul) ne distinguait pas deux sessions : se déconnecter
    effaçait le cookie du navigateur sans pouvoir le refuser ensuite. L'identifiant
    aléatoire, signé avec le secret et l'empreinte du code, rend la révocation
    possible côté serveur.
    """
    message = f"jwdb:{empreinte}:{identifiant}".encode("utf-8")
    signature = hmac.new(secret.encode("utf-8"), message, hashlib.sha256).hexdigest()
    return f"{identifiant}.{signature}"


def session_valide(valeur: str, secret: str, empreinte: str) -> str | None:
    """Identifiant de session si la signature du cookie est bonne, sinon None."""
    identifiant, _, signature = (valeur or "").partition(".")
    if not identifiant or not signature:
        return None
    attendu = jeton_session(secret, empreinte, identifiant).partition(".")[2]
    if not hmac.compare_digest(signature, attendu):
        return None
    return identifiant


def code_acceptable(code: str) -> bool:
    """Au moins 4 caractères, sans espace : un code court reste mémorisable."""
    c = (code or "").strip()
    return len(c) >= 4 and not any(ch.isspace() for ch in c)
