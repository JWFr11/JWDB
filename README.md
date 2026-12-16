# JWDB-01 : panneau Home Assistant

> **Version bêta.** La mise à jour se fait depuis les réglages du panneau,
> sans ligne de commande.
> Le panneau fonctionne au quotidien chez son auteur, mais
> l'interface et le format du profil peuvent encore changer d'une version à
> l'autre. Sauvegarde le dossier `data/` avant chaque mise à jour, et signale
> les défauts rencontrés : c'est ce qui fait avancer le projet.

Panneau Home Assistant distribuable : il découvre l'installation, propose les cartes
réellement possibles, et se règle à la souris. Un seul fichier de profil décrit la maison.

- **4 pages de base** : Dashboard (grille 20 × 20), Énergie, Agenda, Caméras ;
  pages personnalisées possibles.
- **Temps réel** : une connexion WebSocket vers HA, poussée SSE vers les écrans (2 s).
- **Aucun CDN** : la police Inter est embarquée.
- **Le jeton HA n'est jamais renvoyé au navigateur** : les images de caméra sont proxifiées.
  Un changement d'adresse Home Assistant exige de le ressaisir.
- **Code d'accès obligatoire à l'installation** : haché avec un sel (PBKDF2) dans `config.json`, cookie HttpOnly, cinq essais par minute.
- **Plan multi-niveaux** : RDC, étages et cave, avec une pastille de sélection à gauche du plan ;
  les lampes du plan sont cliquables (cercle de 18 px, cible tactile de 40 px). Le bouton
  « Générer depuis les pièces Home Assistant » reprend les étages et areas de HA, même sans
  capteur ; un filtre aide à retrouver une lampe ou une prise (`switch`) dans l’éditeur.
- **Apparence** : couleur et image de fond, opacité de la couleur (voile sur l'image),
  couleur de fond des cartes, opacité des cartes, ombre des cartes (intensité, dureté,
  étalement, décalage vertical et horizontal) visible **uniquement sous la carte**,
  mode nuit automatique (horaires + intensité + couleur du voile), **mode Noël**
  (flocons de neige), styles de texte.

> **Proxmox, pas à pas** : **[TUTORIEL-PROXMOX.md](TUTORIEL-PROXMOX.md)** : de la création
> du conteneur au panneau affiché, 15 minutes, aucune connaissance de Linux.
> Installation ailleurs (NAS, Raspberry Pi, Docker Desktop) : **[INSTALL.md](INSTALL.md)**.
> Ce qu'il faut côté Home Assistant, carte par carte : **[PREREQUIS-HA.md](PREREQUIS-HA.md)**.

## Démarrage rapide

```bash
git clone https://github.com/JWFr11/JWDB.git && cd JWDB
mkdir -p data && chown -R 1000:1000 data
docker compose up -d --build
```

Docker n'est pas encore installé ? Le pas à pas complet est dans
**[INSTALL.md](INSTALL.md)** ; sur Proxmox, suis **[TUTORIEL-PROXMOX.md](TUTORIEL-PROXMOX.md)**.

Profil et configuration vivent dans `./data` (volume). Pour préconfigurer sans assistant :
`cp .env.example .env`, renseigner `HA_URL` et `HA_TOKEN`, relancer.

Sans Docker :

```bash
python3 -m pip install --user websockets
python3 panneau.py --host 0.0.0.0 --port 9142
```

## Fichiers

| Fichier | Rôle |
|---|---|
| `panneau.py` | serveur HTTP/SSE, session HA (WS `state_changed`), pages et API |
| `decouvrir.py` | sonde **lecture seule** : registres, états, familles, cartes possibles |
| `profil.py` | schéma 5 du profil : validation, migration, fusion, écriture atomique |
| `acces.py` | code d'accès : PBKDF2, cookie HMAC, module pur |
| `web/panneau.html` | les pages, la grille, les éditeurs, le tiroir de réglages |
| `web/bienvenue.html` | assistant de premier démarrage / reconfiguration |
| `web/connexion.html` | écran de code d'accès |

## Le profil (schema 5)

`profil.json` décrit tout ce qui est réglable : `maison`, `theme`, `pages` (grille 20 × 20),
`noms_pages`, `ordre_pages`, `plan` (étages et pièces sur un canevas 1600 × 900 ; `pieces`
reste le RDC des profils existants ; `etages` peut venir des étages HA), `cartes` (options des
cartes), `agenda.masquer`, `enfants` (prénom → calendrier d'école), `energie` (tarifs, heures creuses).
Le thème contient `fond_couleur`, `fond_alpha`, `carte_couleur`, `image` (version de
`fond.jpg`), `ombre`, `ombre_durete`, `ombre_etale`, `ombre_decalage`, `ombre_decalage_x`,
`voile`, `voile_couleur`, `bandeau`, `styles`, `themes`, `theme_actif`, `noel`, `nuit_auto`,
`nuit_debut`, `nuit_fin` et `nuit_voile`.

Règles qui protègent une installation :

- **clés inconnues préservées** au niveau racine à la fusion : un client ancien n'efface pas
  un réglage récent (les listes `pages` et `plan` sont remplacées en bloc) ;
- `schema` versionné, `migrer()` idempotent, refus d'un schéma plus récent ;
- écriture atomique (`os.replace`), validation avant écriture ;
- une carte active absente de `ordre` passe à la fin, jamais à la poubelle ;
- le jeton HA n'est **jamais** dans `profil.json`.

## Pages et API

| Route | Rôle |
|---|---|
| `GET /` | le panneau (ou l'assistant si rien n'est configuré) |
| `GET /events` | flux SSE (même JSON que `/api/etat`) |
| `GET /api/etat` | profil, cartes rendues, plan, entités proposables (`?leger=1` sans profil/entités) |
| `GET /api/energie?jour=AAAA-MM-JJ` | bilan d'une journée (cache 60 s) |
| `GET /api/agenda?vue=liste` | jours à venir, devoirs, horaires d'école (cache 60 s) |
| `GET /api/cameras`, `GET /api/camera/<entité>` | liste et image instantanée |
| `GET /api/config` | URL de Home Assistant et fuseau (assistant) |
| `GET /api/sante` | version, état HA, code d'accès (healthcheck) |
| `GET /fond.jpg` | image de fond (stockée à côté du profil, jamais dans le profil) |
| `POST /api/fond` | envoi d'une image JPEG (4 Mo max, redimensionnée par le navigateur) |
| `POST /api/plan/generer` | régénère le plan depuis les pièces HA |
| `POST /api/profil` | fusion du profil (profil ≤ 128 Kio) |
| `POST /api/lampe` | bascule / luminosité / couleur, **entité du plan uniquement** |
| `POST /api/configurer` | test + enregistrement + démarrage de la session |
| `POST /api/connexion`, `POST /api/deconnexion` | code d'accès |
| `POST /api/code` | définit ou retire le code (haché dans `config.json`) |

Dans « Au programme » et « Calendrier », l'ordre des calendriers cochés est l'ordre de
priorité : le premier coché passe en haut, puis les suivants ; à l'intérieur d'un calendrier,
les événements restent triés par heure. Tout décocher est un choix explicite : plus aucun
calendrier. Les tâches terminées sont barrées et retirées de « La maison parle ».

Énergie : le prix ne vient jamais d'un capteur « tarif actuel » (celui de l'intégration
Tarif EDF retarde d'un jour) ; il est calculé depuis la couleur Tempo et les plages heures
creuses (deux plages possibles), ou lu sur les capteurs HC/HP du fournisseur. Sans capteur de
puissance totale, la page le dit au lieu d'afficher un montant faux.

## Sécurité

- **Sans code d'accès**, le panneau est ouvert à tout le réseau local, comme un interrupteur
  mural. Pour un réseau avec des objets IoT, mets un code : **Réglages → Connexion →
  Code d'accès** (ou le champ « Code d'accès » de l'assistant au premier démarrage).
- Le code est stocké haché (PBKDF2, 200 000 itérations, sel aléatoire), jamais en clair.
- Cookie `HttpOnly`, `SameSite=Lax`, 30 jours ; changer le code invalide les sessions.
- En-têtes `X-Frame-Options`, `nosniff`, `Referrer-Policy` sur toutes les réponses ;
  `Content-Security-Policy` sur les pages HTML, les redirections et le flux SSE.
  Les réponses JSON et les images n'embarquent pas de CSP (elles ne rendent pas de HTML).
- Hôtes autorisés : IP, noms courts, `.local`, `.lan`, `.home`, `.ts.net` ; un domaine
  personnalisé s'ajoute avec `JWDB_HOSTS=mon.domaine.fr`.
- Ne pas exposer le panneau sur Internet sans un reverse proxy avec HTTPS.

## Développement

`decouvrir.py` est à la fois la sonde de développement et le module d'analyse
utilisé par le serveur : il est donc embarqué dans l'image. Les autres outils ne
le sont pas :

- `decouvrir.py` : sonde seule (`--url`, `--token-file`, `--json`, `--out`), aussi importée par `panneau.py`.
- `importer.py` : convertit un panneau mural existant (`plan.json`, `layout.json`, `reglages.json`).
- `entites_test.py` : remplit un Home Assistant **de test** (`--complet` pour toutes les cartes).

## Notes de conception

Sur une installation réelle de 1 217 entités, **61 % ont une pièce**, mais seulement
**1 lampe sur 10** et **0 thermomètre sur 2**. Le registre des pièces de HA ne suffit donc pas :
l'assistant propose, l'utilisateur coche. C'est la contrainte qui a façonné l'interface.

## Licence

**MIT**, voir [LICENSE](LICENSE) : usage, modification et redistribution libres, y
compris commerciales, à condition de garder la mention de copyright et l'absence de
garantie.

La police Inter embarquée dans `web/fonts/` est sous **SIL Open Font License 1.1**
(voir `web/fonts/OFL.txt`) : gratuite, y compris pour un usage commercial, sans
obligation autre que de conserver le texte de licence avec les fichiers.

## Signaler une faille

Voir [SECURITY.md](SECURITY.md) : avis privé via l'onglet *Security* du dépôt, jamais
d'issue publique. Le document rappelle aussi les réglages recommandés (code d'accès,
pas d'exposition directe sur Internet).

