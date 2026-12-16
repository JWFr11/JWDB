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
# lecture seule) : ce dossier prend le pas sur celui de l'image.
if [ -f /data/app/panneau.py ]; then
  cd /data/app || exit 1
fi

exec "$@"
