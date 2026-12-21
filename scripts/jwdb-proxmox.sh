#!/usr/bin/env bash
# =============================================================================
#  JWDB : création du conteneur Proxmox + installation
#
#  À lancer SUR LE SERVEUR PROXMOX, en root :
#
#      bash jwdb-proxmox.sh
#
#  Le script pose cinq questions (numéro du conteneur, adresse IP, passerelle,
#  DNS, mot de passe root du conteneur) en proposant à chaque fois la valeur qui
#  correspond à ton infrastructure,
#  affiche un récapitulatif, puis fait tout :
#    1. vérifie que Proxmox est bien là ;
#    2. télécharge le modèle Debian 13 s'il manque ;
#    3. crée le conteneur (1 cœur, 1 Go, 8 Go, nesting activé pour Docker) ;
#    4. le démarre et attend le réseau ;
#    5. lance install.sh à l'intérieur (Docker, application, démarrage) ;
#    6. affiche l'adresse à ouvrir dans le navigateur.
#
#  Rien n'est modifié sur l'hôte : le conteneur est la seule chose créée.
#
#  Options (toutes facultatives ; ce qui est fourni n'est pas demandé) :
#    --ctid 220             numéro du conteneur
#    --ip 192.168.1.50/24   adresse du panneau
#    --gw 192.168.1.1       passerelle (box, routeur ou pare-feu)
#    --dns 192.168.1.1      serveur DNS (par défaut : la passerelle)
#    --motdepasse secret    mot de passe root du conteneur (vide = aléatoire)
#    --bridge vmbr0         pont réseau (par défaut : vmbr0)
#    --nom jwdb             nom du conteneur
#    --memoire 1024         mémoire en Mo
#    --disque 8             disque en Go
#    --stockage local-lvm   stockage des disques (détecté si absent)
#    --modele local:vztmpl/debian-13-standard_13.6-1_amd64.tar.zst
#    --depot URL            dépôt git de l'application
#    --oui                  ne pose aucune question et ne demande pas confirmation
#    --aide                 affiche cette aide
# =============================================================================
set -euo pipefail

ICI=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
CTID=""; NOM="jwdb"; IP=""; GW=""; DNS=""; BRIDGE=""; MOTDEPASSE=""; GENERE=0
MEMOIRE=1024; DISQUE=8; STOCKAGE=""; MODELE=""
DEPOT="${DEPOT:-https://github.com/JWFr11/JWDB.git}"
# Adresse des fichiers bruts du dépôt : sert à récupérer install.sh quand ce
# script a été téléchargé seul (cas du tutoriel : un simple curl).
DEPOT_BRUT="${DEPOT_BRUT:-https://raw.githubusercontent.com/JWFr11/JWDB/main}"
OUI=0

etape() { printf '\n\033[1;33m→ %s\033[0m\n' "$*"; }
info()  { printf '   %s\n' "$*"; }
fini()  { printf '\n\033[1;32m✔ %s\033[0m\n' "$*"; }
stop()  { printf '\n\033[1;31m✘ %s\033[0m\n' "$*" >&2; exit 1; }

while [ $# -gt 0 ]; do
  case "$1" in
    --ctid) CTID="$2"; shift 2 ;;
    --ip) IP="$2"; shift 2 ;;
    --gw) GW="$2"; shift 2 ;;
    --dns) DNS="$2"; shift 2 ;;
    --motdepasse) MOTDEPASSE="$2"; shift 2 ;;
    --bridge) BRIDGE="$2"; shift 2 ;;
    --nom) NOM="$2"; shift 2 ;;
    --memoire) MEMOIRE="$2"; shift 2 ;;
    --disque) DISQUE="$2"; shift 2 ;;
    --stockage) STOCKAGE="$2"; shift 2 ;;
    --modele) MODELE="$2"; shift 2 ;;
    --depot) DEPOT="$2"; shift 2 ;;
    --oui|-y) OUI=1; shift ;;
    --aide|-h|--help) sed -n '2,36p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
    *) stop "Option inconnue : $1 (--aide pour la liste)" ;;
  esac
done

# --- 1. vérifications et valeurs de l'infrastructure -------------------------
[ "$(id -u)" -eq 0 ] || stop "Ce script s'exécute en root, sur le serveur Proxmox."
command -v pct >/dev/null || stop "pct est introuvable : ce script doit tourner sur Proxmox VE, pas dans un conteneur."

# Passerelle réelle de l'hôte : box, routeur ou pare-feu, peu importe.
GW_DEFAUT=$(ip -4 route show default 2>/dev/null | awk '{print $3; exit}')
# Réseau de l'hôte, pour proposer une adresse dans le même /24.
RESEAU_DEFAUT=$(ip -4 -o addr show scope global 2>/dev/null | awk '{print $4}' | cut -d/ -f1 | head -1 | cut -d. -f1-3)
# Pont réseau : vmbr0 s'il existe, sinon le premier vmbr*.
if [ -z "$BRIDGE" ]; then
  for b in $(ip -o link show 2>/dev/null | awk -F': ' '{print $2}' | grep '^vmbr'); do BRIDGE="$b"; break; done
  [ -n "$BRIDGE" ] || BRIDGE=vmbr0
fi

# Propose la première adresse libre à partir de x.50 (utile sur un réseau déjà rempli).
suggerer_ip() {
  [ -n "$RESEAU_DEFAUT" ] || return 0
  for n in 50 51 52 60 61 80 100 101 150 200 201; do
    if ! ping -c1 -W1 "$RESEAU_DEFAUT.$n" >/dev/null 2>&1; then
      echo "$RESEAU_DEFAUT.$n"
      return 0
    fi
  done
}

# question <libellé> <valeur proposée> : laisse l'utilisateur choisir.
question() {
  local libelle="$1" defaut="${2:-}" reponse=""
  if [ "$OUI" -eq 1 ]; then echo "$defaut"; return 0; fi
  if [ ! -t 0 ]; then
    [ -n "$defaut" ] || stop "Entrée non interactive : fournis la valeur en option (--aide)."
    echo "$defaut"; return 0
  fi
  if [ -n "$defaut" ]; then
    read -rp "   $libelle [$defaut] : " reponse
  else
    read -rp "   $libelle : " reponse
  fi
  echo "${reponse:-$defaut}"
}

ipv4_valide() { [[ "$1" =~ ^[0-9]{1,3}(\.[0-9]{1,3}){3}$ ]]; }

# --- 2. questions ------------------------------------------------------------
printf '\n\033[1mJWDB : quatre questions, puis le script travaille seul.\033[0m\n'
printf '   (Entrée = valeur proposée entre crochets)\n\n'

if [ -z "$CTID" ]; then
  CTID=$(question "Numéro du conteneur" "$(pvesh get /cluster/nextid 2>/dev/null || echo 220)")
fi
[[ "$CTID" =~ ^[0-9]+$ ]] || stop "Numéro de conteneur invalide : $CTID"
pct status "$CTID" >/dev/null 2>&1 && stop "Le conteneur $CTID existe déjà : choisis un autre numéro."

if [ -z "$IP" ]; then
  IP=$(question "Adresse IP du panneau (réseau $RESEAU_DEFAUT.0/24)" "$(suggerer_ip)")
fi
case "$IP" in */*) ;; *) IP="$IP/24" ;; esac
ipv4_valide "${IP%%/*}" || stop "Adresse IP invalide : $IP"

if [ -z "$GW" ]; then
  GW=$(question "Passerelle (box, routeur ou pare-feu)" "$GW_DEFAUT")
fi
ipv4_valide "$GW" || stop "Passerelle invalide : $GW"

if [ -z "$DNS" ]; then
  DNS=$(question "Serveur DNS" "$GW")
fi
ipv4_valide "$DNS" || stop "Serveur DNS invalide : $DNS"

if [ -z "$MOTDEPASSE" ]; then
  MOTDEPASSE=$(question "Mot de passe root du conteneur (Entrée = aléatoire)" "")
fi
if [ -n "$MOTDEPASSE" ] && [ "${#MOTDEPASSE}" -lt 5 ]; then
  stop "Le mot de passe doit faire au moins 5 caractères (exigence de Proxmox)."
fi
if [ -z "$MOTDEPASSE" ]; then
  MOTDEPASSE=$(openssl rand -base64 9)
  GENERE=1
fi

if [ -z "$STOCKAGE" ]; then
  for s in local-lvm local; do
    if pvesm status 2>/dev/null | awk '{print $1}' | grep -qx "$s"; then STOCKAGE="$s"; break; fi
  done
fi
[ -n "$STOCKAGE" ] || stop "Aucun stockage trouvé (précise --stockage)."

# --- 3. récapitulatif --------------------------------------------------------
printf '\n\033[1mRécapitulatif\033[0m\n'
printf '   Conteneur    %s  (%s, %s Go, %s Mo)\n' "$CTID" "$NOM" "$DISQUE" "$MEMOIRE"
printf '   Adresse      %s\n' "$IP"
printf '   Passerelle   %s\n' "$GW"
printf '   DNS          %s\n' "$DNS"
printf '   Pont         %s\n' "$BRIDGE"
printf '   Stockage     %s\n' "$STOCKAGE"
if [ "$GENERE" -eq 1 ]; then
  printf '   Mot de passe root : aléatoire (affiché à la fin)\n'
else
  printf '   Mot de passe root : celui que tu as choisi\n'
fi
if [ "$OUI" -eq 0 ] && [ -t 0 ]; then
  read -rp $'\n   Créer ce conteneur ? [O/n] ' OK
  case "${OK:-o}" in [oOyY]*) ;; *) stop "Abandonné, rien n'a été créé." ;; esac
fi

# --- 4. modèle Debian --------------------------------------------------------
etape "Modèle Debian 13"
if [ -z "$MODELE" ]; then
  MODELE=$(pveam list local 2>/dev/null | awk '/debian-13-standard/{print $1; exit}')
fi
if [ -z "$MODELE" ]; then
  info "absent : téléchargement (environ 120 Mo)"
  pveam update >/dev/null
  NOM_MODELE=$(pveam available --section system | awk '/debian-13-standard/{print $2; exit}')
  [ -n "$NOM_MODELE" ] || stop "Modèle debian-13-standard introuvable dans le catalogue Proxmox."
  pveam download local "$NOM_MODELE" >/dev/null
  MODELE="local:vztmpl/$NOM_MODELE"
fi
info "$MODELE"

# --- 5. conteneur ------------------------------------------------------------
etape "Création du conteneur $CTID ($NOM), adresse $IP"
# --features nesting=1,keyctl=1 : sans nesting, Docker refuse de démarrer.
pct create "$CTID" "$MODELE" \
  --hostname "$NOM" \
  --cores 1 --memory "$MEMOIRE" --swap 512 \
  --rootfs "$STOCKAGE:$DISQUE" \
  --net0 "name=eth0,bridge=$BRIDGE,ip=$IP,gw=$GW" \
  --nameserver "$DNS" \
  --unprivileged 1 --features nesting=1,keyctl=1 \
  --onboot 1 --password "$MOTDEPASSE" \
  --description "JWDB : Dashboard pour Home Assistant" >/dev/null
info "créé"

etape "Démarrage"
pct start "$CTID"
for _ in $(seq 1 40); do
  pct exec "$CTID" -- ping -c1 -W1 "$GW" >/dev/null 2>&1 && break
  sleep 1
done
pct exec "$CTID" -- ping -c1 -W1 "$GW" >/dev/null 2>&1 \
  || stop "Le conteneur n'a pas de réseau : vérifie l'adresse, la passerelle et le pont $BRIDGE."
info "en ligne"

# --- 6. le DNS répond-il vraiment ? ------------------------------------------
# Un DNS injoignable (9.9.9.9 bloqué par le routeur, par exemple) ne se voit
# qu'au moment du téléchargement des images Docker, plusieurs minutes plus tard.
dns_ok() { pct exec "$CTID" -- getent hosts deb.debian.org >/dev/null 2>&1; }
etape "Vérification du DNS ($DNS)"
if ! dns_ok; then
  if [ "$DNS" != "$GW" ]; then
    info "$DNS ne répond pas : nouvel essai avec la passerelle $GW"
    pct set "$CTID" --nameserver "$GW" >/dev/null
    pct reboot "$CTID" >/dev/null 2>&1 || { pct stop "$CTID" >/dev/null 2>&1; pct start "$CTID"; }
    for _ in $(seq 1 40); do dns_ok && break; sleep 1; done
  fi
  if dns_ok; then
    DNS="$GW"
    info "DNS basculé sur $GW"
  else
    stop "Aucun serveur DNS ne répond depuis le conteneur. Corrige-le avec :
       pct set $CTID --nameserver 192.168.1.1   (l'adresse de ta box)
       pct reboot $CTID
     puis relance : pct exec $CTID -- bash /root/install.sh"
  fi
else
  info "DNS joignable"
fi

# --- 7. installation ---------------------------------------------------------
INSTALL_LOCAL="$ICI/install.sh"
if [ ! -f "$INSTALL_LOCAL" ]; then
  # Script téléchargé seul : install.sh vient du même dépôt.
  etape "Téléchargement de install.sh"
  INSTALL_LOCAL=$(mktemp /tmp/jwdb-install.XXXXXX.sh)
  curl -fsSL "$DEPOT_BRUT/install.sh" -o "$INSTALL_LOCAL" \
    || stop "install.sh introuvable : télécharge le dépôt complet (git clone) puis relance."
  # Empreinte affichée pour comparaison avec la page des versions ; si
  # JWDB_INSTALL_SHA256 est renseignée, le script refuse une autre empreinte.
  EMPREINTE=$(sha256sum "$INSTALL_LOCAL" | cut -d' ' -f1)
  info "récupéré (sha256 $EMPREINTE)"
  if [ -n "${JWDB_INSTALL_SHA256:-}" ] && [ "$EMPREINTE" != "$JWDB_INSTALL_SHA256" ]; then
    stop "Empreinte de install.sh différente de JWDB_INSTALL_SHA256 : installation arrêtée."
  fi
fi

etape "Copie de install.sh dans le conteneur"
pct push "$CTID" "$INSTALL_LOCAL" /root/install.sh
etape "Installation (Docker, application, démarrage)"
pct exec "$CTID" -- env DEPOT="$DEPOT" bash /root/install.sh

# --- 8. résumé ---------------------------------------------------------------
HOTE=${IP%%/*}
fini "JWDB tourne dans le conteneur $CTID."
printf '\n   Adresse à ouvrir depuis un autre appareil :\n\n'
printf '       \033[1;36mhttp://%s:9142/\033[0m\n\n' "$HOTE"
if [ "$GENERE" -eq 1 ]; then
  printf '   Mot de passe root du conteneur (console Proxmox) : \033[1m%s\033[0m\n' "$MOTDEPASSE"
fi
printf '   Console : Proxmox → conteneur %s → Console\n' "$CTID"
printf '   Sauvegarde : Proxmox → conteneur %s → Backup → Backup now\n\n' "$CTID"
