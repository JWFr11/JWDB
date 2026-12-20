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
- Le **code d'accès** est stocké **haché** (PBKDF2 + sel) dans `config.json` ;
  la session est un cookie HMAC `HttpOnly`.
- Rien n'est envoyé ailleurs qu'à l'adresse Home Assistant configurée. Aucun
  CDN, aucune police distante, aucune statistique.

## Réglages recommandés

1. L'assistant de démarrage **exige un code d'accès**. C'est lui qui empêche
   un appareil du réseau d'ouvrir le panneau et de commander la maison. Change-le
   s'il a pu être vu par quelqu'un (Réglages → Mise en page → Code d'accès, en bas du volet).
2. **Ne publie jamais le port 9142 sur Internet.** Pour un accès à distance,
   passe par un reverse proxy avec TLS et authentification, et renseigne
   `JWDB_HOSTS` avec le nom de domaine utilisé (le serveur refuse les autres
   en-têtes `Host`).
3. Le conteneur tourne **sans privilèges** : `cap_drop: ALL`,
   `no-new-privileges`, système de fichiers en lecture seule (`read_only`) avec
   `/tmp` en mémoire, et l'application abandonne root pour `PUID:PGID`. Le
   volume `./data` reste le seul endroit inscriptible.
4. `./data` contient le jeton et le profil : sauvegarde-le, ne le publie pas,
   et garde-le en `600`.

## Limites connues

- Tant qu'aucun code n'est défini, `POST /api/configurer` est ouvert au réseau
  local : c'est ce qui permet l'assistant de premier démarrage. Il refuse
  d'enregistrer une configuration sans code.
- Le code d'accès est limité à cinq essais par minute et par adresse, puis
  bloqué dix minutes après dix échecs. Le compteur vit en mémoire : redémarrer
  le panneau le remet à zéro.
- Le panneau peut commander des appareils : ne le laisse pas accessible à un
  réseau que tu ne contrôles pas.
- Le jeton Home Assistant, s'il est fourni par variables d'environnement
  (`HA_TOKEN`), est visible dans `docker inspect`. Préfère l'assistant, qui
  l'écrit dans `config.json` en `600`.
