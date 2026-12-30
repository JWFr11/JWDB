# Sécurité

JWDB est un panneau **pour réseau local**. Il parle à Home Assistant avec un
jeton, affiche des données de la maison et peut commander des lampes et des
prises. Il n'a pas été conçu pour être exposé directement sur Internet.

## Signaler un problème

N'ouvre **pas** d'issue publique pour une faille : utilise l'onglet
**Security → Report a vulnerability** du dépôt (avis privé). Indique la version
(`/api/sante` → `version`), ce que tu as observé et, si possible, la requête ou
le fichier concerné. Une réponse arrive sous quelques jours.

## Versions suivies

| Version | Suivie |
|---|---|
| 1.0.x (bêta) | oui |

## Ce que le logiciel fait de tes secrets

- Le **jeton Home Assistant** est écrit dans `config.json` (droits `600`) à
  côté du profil, et n'est jamais renvoyé au navigateur. Les images de caméra
  passent par le serveur (`/api/camera/…`), le jeton reste côté serveur.
- Le **code d'accès** est stocké **haché** (PBKDF2 + sel) dans `config.json` ; fourni par
  `PANNEAU_CODE`, il n'y est pas écrit et le sel est dérivé du secret. La session est un
  cookie HMAC `HttpOnly`.
- Rien n'est envoyé ailleurs qu'à l'adresse Home Assistant configurée, aux
  exceptions près : toutes les 30 minutes, le panneau interroge l'API GitHub du
  dépôt (dernière étiquette, dernier commit) pour savoir si une mise à jour
  existe ; la carte Bourse interroge l'API Yahoo Finance, et seuls les symboles
  suivis (par exemple `AI.PA`) partent dans la requête. Aucune donnée de la
  maison n'y passe. Aucun CDN, aucune police distante, aucune statistique.

## Réglages recommandés

1. L'assistant de démarrage **exige un code d'accès**. C'est lui qui empêche
   un appareil du réseau d'ouvrir le panneau et de commander la maison. Change-le
   s'il a pu être vu par quelqu'un (Réglages → Mise en page → Code d'accès, en bas du volet).
2. **Ne publie jamais le port 9142 sur Internet.** Pour un accès à distance,
   passe par un reverse proxy avec TLS et authentification, et renseigne
   `JWDB_HOSTS` avec le nom de domaine utilisé (le serveur refuse les autres
   en-têtes `Host`). Pense aussi à `JWDB_PROXY=1` : sans lui, l'en-tête
   `X-Forwarded-For` n'est pas cru et tous les essais de code comptent pour
   l'adresse du proxy.
3. Le conteneur tourne **sans privilèges** : `cap_drop: ALL`,
   `no-new-privileges`, système de fichiers en lecture seule (`read_only`) avec
   `/tmp` en mémoire, et l'image tourne directement avec l'utilisateur
   `PUID:PGID` sans jamais passer par root. Le volume `./data` reste le seul
   endroit inscriptible.
4. `./data` contient le jeton et le profil : sauvegarde-le, ne le publie pas,
   et garde-le en `600`.

## Mises à jour

- Rien ne s'installe sans un clic : le panneau signale une nouveauté (pastille sur
  la roue des réglages), il ne l'applique que sur « Mettre à jour ».
- Le code vient du dépôt GitHub en HTTPS, pour le commit annoncé par l'API GitHub
  (et non pour une branche qui pourrait bouger entre la vérification et le
  téléchargement). Il n'y a **pas** de signature : un compte GitHub compromis
  pourrait publier du code malveillant, comme pour toute installation qui suit un
  dépôt. C'est le prix d'une mise à jour en un clic ; pour une installation qui
  doit survivre à cela, installe depuis un commit vérifié et désactive le bouton.
- Le script `scripts/jwdb-proxmox.sh` affiche l'empreinte sha256 de `install.sh`
  quand il le télécharge ; la variable `JWDB_INSTALL_SHA256` permet d'imposer une
  empreinte connue et d'arrêter l'installation si elle diffère.

## Limites connues

- Tant qu'aucun code n'est défini, `POST /api/configurer` est ouvert au réseau
  local : c'est ce qui permet l'assistant de premier démarrage. Il refuse
  d'enregistrer une configuration sans code.
- Le code d'accès est limité à cinq essais par minute et par adresse, à trente
  essais par minute toutes adresses confondues, puis bloqué dix minutes après dix
  échecs. Les compteurs vivent en mémoire : redémarrer le panneau les remet à zéro.
- Les déconnexions sont mémorisées dans `sessions-revoquees.json` (à côté de
  `config.json`, droits `600`) : effacer ce fichier annule les révocations.
- Le panneau plafonne les écrans connectés en temps réel (32 flux) et les
  connexions simultanées (64) ; au-delà, la requête reçoit un refus court (503).
- Le panneau peut commander des appareils : ne le laisse pas accessible à un
  réseau que tu ne contrôles pas.
- Le jeton Home Assistant, s'il est fourni par variables d'environnement
  (`HA_TOKEN`), est visible dans `docker inspect`. Préfère l'assistant, qui
  l'écrit dans `config.json` en `600`.
