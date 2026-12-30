FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    TZ=Europe/Paris \
    PORT=9142

# tzdata : fuseaux horaires pour ZoneInfo. Rien d'autre : le conteneur ne tourne
# pas en root, donc pas besoin de gosu ni d'outil de changement d'utilisateur.
RUN apt-get update \
 && apt-get install -y --no-install-recommends tzdata \
 && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

COPY panneau.py decouvrir.py profil.py acces.py ./
COPY web ./web
COPY docker-entrypoint.sh /usr/local/bin/docker-entrypoint.sh
RUN chmod +x /usr/local/bin/docker-entrypoint.sh \
 && mkdir -p /data && chown 1000:1000 /data

# Date de construction : docker-entrypoint.sh la compare à celle de /data/app
# (code posé par le bouton de mise à jour) et prend le plus récent des deux.
RUN date -u +%s > /app/.build-date

EXPOSE 9142

HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
  CMD python3 -c "import json,urllib.request,sys; d=json.load(urllib.request.urlopen('http://127.0.0.1:9142/api/sante', timeout=3)); sys.exit(0 if (not d.get('configure') or d.get('ha_ok')) else 1)"

# Aucun privilège : l'application n'a jamais besoin d'être root. Le volume /data
# doit appartenir à cet utilisateur (PUID:PGID dans docker-compose.yml).
USER 1000:1000

ENTRYPOINT ["docker-entrypoint.sh"]
CMD ["python3", "panneau.py", "--host", "0.0.0.0", "--port", "9142", \
     "--profil", "/data/profil.json", "--config", "/data/config.json"]
