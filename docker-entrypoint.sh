#!/bin/sh
# Le conteneur tourne sans privilèges : on vérifie seulement que /data est
# inscriptible par l'utilisateur courant, sinon on le dit clairement au lieu de
# laisser Python planter sur un « Permission denied ».
set -e

if [ ! -d /data ]; then
  echo "ERREUR : /data n'existe pas. Monte un volume : - ./data:/data" >&2
  exit 1
fi

if [ ! -w /data ]; then
  echo "ERREUR : /data n'est pas inscriptible par l'utilisateur $(id -u):$(id -g)." >&2
  echo "Sur l'hôte : sudo chown -R $(id -u):$(id -g) ./data" >&2
  echo "Ou règle PUID/PGID dans docker-compose.yml sur le propriétaire de ./data." >&2
  exit 1
fi

# Le panneau peut mettre à jour son propre code dans /data/app (l'image est en
# lecture seule). L'image et ce dossier portent chacun leur date de pose : le
# plus récent gagne, sinon une image reconstruite après coup restait ignorée.
if [ -f /data/app/panneau.py ]; then
  date_image=$(cat /app/.build-date 2>/dev/null || echo 0)
  date_app=$(cat /data/app/.build-date 2>/dev/null || echo 0)
  case "$date_image" in ''|*[!0-9]*) date_image=0 ;; esac
  case "$date_app" in ''|*[!0-9]*) date_app=0 ;; esac
  if [ "$date_app" = "0" ]; then
    # Installations antérieures à cette date : on se rabat sur l'âge du fichier.
    date_app=$(stat -c %Y /data/app/panneau.py 2>/dev/null || echo 0)
  fi
  if [ "$date_app" -gt "$date_image" ]; then
    cd /data/app || exit 1
  fi
fi

exec "$@"
