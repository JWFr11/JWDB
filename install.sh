#!/usr/bin/env bash
# =============================================================================
#  JWDB : installation en une seule commande
#
#  À lancer DANS le conteneur Proxmox (ou sur une machine Debian/Ubuntu), en
#  root :
#
#      bash install.sh
#
#  Ce que le script fait, dans l'ordre :
#    1. installe git et curl s'ils manquent ;
#    2. installe Docker s'il manque ;
#    3. récupère l'application dans /opt/jwdb ;
#    4. prépare le dossier des données et lui donne les bons droits ;
#    5. construit l'image et démarre le panneau ;
#    6. affiche l'adresse à ouvrir dans le navigateur.
#
#  Le relancer met à jour l'application. Le dossier /opt/jwdb/data (profil,
#  configuration, jeton, image de fond) n'est jamais effacé.
#
#  Le service jwdb-maj (bouton « Mettre à jour » du panneau) n'est posé que
#  pour une installation avec Git. Sur un dossier sans Git (archive ZIP), le
#  panneau télécharge lui-même la nouvelle archive dans son volume data/.
# =============================================================================
set -euo pipefail

DEPOT="${DEPOT:-https://github.com/JWFr11/JWDB.git}"
DEST="${DEST:-/opt/jwdb}"
PORT="${PORT:-9142}"

etape() { printf '\n\033[1;33m→ %s\033[0m\n' "$*"; }
info()  { printf '   %s\n' "$*"; }
fini()  { printf '\n\033[1;32m✔ %s\033[0m\n' "$*"; }
stop()  { printf '\n\033[1;31m✘ %s\033[0m\n' "$*" >&2; exit 1; }

# --- 0. vérifications --------------------------------------------------------
if [ "$(id -u)" -ne 0 ]; then
  stop "Ce script s'exécute en root. Relance-le avec : sudo bash install.sh"
fi
command -v apt-get >/dev/null || stop "Ce script vise Debian/Ubuntu. Suis INSTALL.md pour un autre système."

# --- 1. git et curl ----------------------------------------------------------
etape "Installation de git et curl (ils servent à télécharger l'application)"
if command -v git >/dev/null && command -v curl >/dev/null; then
  info "déjà présents"
else
  apt-get update -qq >/dev/null 2>&1 || true
  if DEBIAN_FRONTEND=noninteractive apt-get install -y -qq git curl ca-certificates >/tmp/apt.log 2>&1; then
    info "installés"
  else
    tail -20 /tmp/apt.log
    stop "L'installation de git et curl a échoué (voir ci-dessus)."
  fi
fi

# --- 2. Docker ---------------------------------------------------------------
etape "Installation de Docker (le moteur qui fait tourner le panneau)"
if command -v docker >/dev/null; then
  info "déjà présent : $(docker --version)"
else
  # Dépôt officiel Docker : les paquets sont signés par sa clé GPG, que apt
  # vérifie. On n'exécute pas un script téléchargé à la volée.
  . /etc/os-release 2>/dev/null || true
  DISTRO_ID="${ID:-debian}"
  CODENAME="${VERSION_CODENAME:-bookworm}"
  info "ajout du dépôt officiel Docker (paquets signés), 30 à 60 secondes…"
  ok=0
  for essai in 1 2; do
    if (
      install -m 0755 -d /etc/apt/keyrings &&
      curl -fsSL "https://download.docker.com/linux/$DISTRO_ID/gpg" -o /etc/apt/keyrings/docker.asc &&
      chmod a+r /etc/apt/keyrings/docker.asc &&
      echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.asc] https://download.docker.com/linux/$DISTRO_ID $CODENAME stable" > /etc/apt/sources.list.d/docker.list &&
      apt-get update -qq &&
      DEBIAN_FRONTEND=noninteractive apt-get install -y -qq docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin
    ) >/tmp/docker-install.log 2>&1; then ok=1; break; fi
    info "essai $essai en échec (réseau ou miroir Debian), nouvelle tentative dans 5 secondes"
    sleep 5
    apt-get update -qq >/dev/null 2>&1 || true
  done
  if [ "$ok" -ne 1 ]; then
    tail -8 /tmp/docker-install.log
    stop "Docker n'a pas pu s'installer (voir les lignes ci-dessus)."
  fi
  info "installé : $(docker --version)"
fi
systemctl enable --now docker >/dev/null 2>&1 || true

# --- 3. l'application --------------------------------------------------------
etape "Récupération de l'application dans $DEST"
if [ -d "$DEST/.git" ]; then
  git -C "$DEST" pull --ff-only
  info "mise à jour de l'installation existante"
elif [ -d "$DEST" ] && [ -f "$DEST/panneau.py" ]; then
  info "dossier déjà présent, conservé tel quel"
else
  git clone --depth 1 "$DEPOT" "$DEST" \
    || stop "Téléchargement impossible. Dépôt privé ou réseau coupé : suis TUTORIEL-PROXMOX.md (repli ZIP)."
fi

# --- 4. dossier des données --------------------------------------------------
etape "Préparation du dossier des données ($DEST/data)"
mkdir -p "$DEST/data"
# L'application tourne sous l'utilisateur 1000 (jamais root) : ce dossier doit
# lui appartenir, sinon le conteneur redémarre en boucle.
chown -R 1000:1000 "$DEST/data"
info "créé et attribué à l'utilisateur 1000"

# --- 5. construction et démarrage -------------------------------------------
etape "Construction de l'image et démarrage (environ 30 secondes)"
cd "$DEST"
if ! docker compose up -d --build; then
  info "échec du build : désactivation d'IPv6 dans le conteneur et nouvel essai"
  sysctl -qw net.ipv6.conf.all.disable_ipv6=1 2>/dev/null || true
  sysctl -qw net.ipv6.conf.default.disable_ipv6=1 2>/dev/null || true
  sysctl -qw net.ipv6.conf.eth0.disable_ipv6=1 2>/dev/null || true
  docker compose up -d --build || stop "Le build échoue encore : docker compose logs --tail 30"
fi

# Le conteneur n'a pas Git : ce fichier lui dit quel commit il fait tourner,
# ce qui permet au bouton « Mettre à jour » de comparer avec GitHub. Écrit avant
# le démarrage, pour que le panneau annonce les changements dès le premier tour.
git -C "$DEST" rev-parse --short HEAD > "$DEST/data/commit" 2>/dev/null || true
chown 1000:1000 "$DEST/data/commit" 2>/dev/null || true

# --- 5 bis. mise à jour depuis le panneau ------------------------------------
# Le bouton « Mettre à jour » des réglages écrit un fichier dans data/ : ce
# service le surveille et reconstruit l'image. Sans lui, le bouton ne peut rien
# faire, le conteneur n'ayant pas accès au moteur Docker.
if [ -d "$DEST/.git" ] && command -v systemctl >/dev/null 2>&1; then
  etape "Mise à jour depuis les réglages du panneau"
  cat > /etc/systemd/system/jwdb-maj.service <<UNIT
[Unit]
Description=JWDB : reconstruction et redemarrage demandes par le panneau

[Service]
Type=oneshot
WorkingDirectory=$DEST
ExecStart=/bin/bash -c 'rm -f $DEST/data/maj-demande && git -C $DEST pull --ff-only && docker compose up -d --build && git -C $DEST rev-parse --short HEAD > $DEST/data/commit && chown 1000:1000 $DEST/data/commit'
UNIT
  cat > /etc/systemd/system/jwdb-maj.path <<UNIT
[Unit]
Description=JWDB : surveille la demande de mise a jour

[Path]
PathExists=$DEST/data/maj-demande
Unit=jwdb-maj.service

[Install]
WantedBy=multi-user.target
UNIT
  systemctl daemon-reload >/dev/null 2>&1 || true
  if systemctl enable --now jwdb-maj.path >/dev/null 2>&1; then
    # marqueur lisible depuis le conteneur : le bouton sait qu'il fonctionne
    touch "$DEST/data/maj-auto"
    info "bouton « Mettre à jour » actif"
  else
    info "surveillance non activée : la mise à jour se fait par la commande"
  fi
fi

# --- 6. attente de la santé --------------------------------------------------
etape "Attente du démarrage du panneau"
for _ in $(seq 1 60); do
  if curl -fsS "http://127.0.0.1:$PORT/api/sante" >/dev/null 2>&1; then
    break
  fi
  sleep 1
done
curl -fsS "http://127.0.0.1:$PORT/api/sante" >/dev/null 2>&1 \
  || { docker compose logs --tail 30; stop "Le panneau ne répond pas sur le port $PORT."; }

# --- 7. adresse --------------------------------------------------------------
IP=$(ip -4 -o addr show scope global | awk '{print $4}' | cut -d/ -f1 | head -1)
fini "JWDB est installé et démarré."
printf '\n   Ouvre cette adresse depuis un autre appareil du réseau :\n\n'
printf '       \033[1;36mhttp://%s:%s/\033[0m\n\n' "${IP:-adresse-du-conteneur}" "$PORT"
echo "   La page « Bienvenue » demande :"
echo "     · l'adresse de Home Assistant (http://…:8123)"
echo "     · un jeton d'accès longue durée (Home Assistant → Profil → Sécurité)"
echo "     · un code d'accès de 4 caractères minimum, obligatoire"
echo
echo "   Suivre l'état :  cd $DEST && docker compose ps && docker compose logs -f"
echo "   Mettre à jour :  bouton dans Réglages, ou bash $DEST/install.sh"
echo
