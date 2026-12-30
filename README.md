# JWDB : Dashboard, panneau Home Assistant

> **Version bêta.** La mise à jour se fait depuis les réglages du panneau,
> sans ligne de commande.
> Le panneau fonctionne au quotidien chez son auteur, mais
> l'interface et le format du profil peuvent encore changer d'une version à
> l'autre. Sauvegarde le dossier `data/` avant chaque mise à jour, et signale
> les défauts rencontrés : c'est ce qui fait avancer le projet.
> La version installée est affichée dans le panneau (**Réglages → Mise en page →
> Mise à jour**) et sur `GET /api/sante`.

Panneau Home Assistant distribuable : il découvre l'installation, propose les cartes
réellement possibles, et se règle à la souris. Un seul fichier de profil décrit la maison.

- **Pages** : Dashboard (grille 20 × 20, toujours présent), Énergie, Agenda, Finance et Caméras ;
  pages personnalisées possibles ; toutes peuvent être supprimées sauf Dashboard (nom, ordre,
  ajout, suppression) ; les onglets de pages du bandeau ont tous la largeur du plus grand.
- **Caméras** : une caméra `camera.*` détectée dans Home Assistant (même ajoutée après
  l'installation) se pose seule sur la page Caméras ; une caméra retirée à la main n'est pas
  remise. Sans caméra dans HA, la page le dit et peut être supprimée.
- **Temps réel** : une connexion WebSocket vers HA, poussée SSE vers les écrans (2 s).
- **Aucun CDN** : toutes les polices sont servies par le panneau (polices système,
  Zen Maru Gothic, Shippori Mincho, M PLUS Rounded 1c, Zen Kaku Gothic New, Kiwi Maru,
  Kosugi Maru, Share Tech Mono, et une police katakana pour l'écran Matrix).
- **Le jeton HA n'est jamais renvoyé au navigateur** : les images de caméra sont proxifiées.
  Un changement d'adresse Home Assistant exige de le ressaisir ; le jeton seul se change
  dans **Réglages → Mise en page → Connexion**.
- **Code d'accès obligatoire à l'installation** : haché avec un sel (PBKDF2) dans `config.json`, cookie HttpOnly, cinq essais par minute.
- **Plan multi-niveaux** : RDC, étages et cave, avec une pastille de sélection à gauche du plan ;
  une pièce se redimensionne par ses bords, et tirer un coin vers l'intérieur coupe l'angle
  (« Remettre les angles droits » revient au rectangle) ; les lampes du plan sont cliquables
  (cercle de 36 px de diamètre, cible tactile de 80 px). Le bouton
  « Générer depuis les pièces Home Assistant » reprend les étages et areas de HA, même sans
  capteur ; un filtre aide à retrouver une lampe ou une prise (`switch`) dans l’éditeur.
- **Apparence** : thème enregistré (thèmes préinstallés ou personnels), fond d'écran du thème,
  image de fond, couleur et opacité de la couleur (voile sur l'image), couleur et opacité des
  cartes, ombre des cartes (intensité, dureté, étalement, décalage vertical et horizontal)
  visible **uniquement sous la carte**, police globale, taille globale, bandeau de navigation
  (haut ou bas), clavier tactile, **voile de nuit** (mode nuit automatique : horaires,
  intensité, couleur du voile), **mode Noël** (flocons de neige), **pluie Matrix** en fond
  (thème Matrix, vert classique ou couleur d'accent), styles de texte.
- **7 thèmes préinstallés** avec leur fond d'écran illustré (1920 × 1080) : Yorugao (le socle
  sobre), Sakura, Tsubaki, Himawari, Kinmokusei, Fuji, Ajisai, plus **Matrix** (Share Tech
  Mono, pluie en fond). Un thème personnalisé ne règle que les options d'apparence.
- **Écrans de veille** : Matrix (classique) ou Matrix en couleur d'accent, horloge + consommation,
  ou **cadre photo**. Temps d'inactivité réglable ; le cadre photo lit un dossier du serveur
  (montage local ou réseau, lecture seule) ou le dossier géré `photos/`, où l'on ajoute et
  retire des photos depuis le navigateur (jpg, png, webp, gif, bmp ; 25 Mo par envoi). Durée
  par photo, fondu, ordre aléatoire et cadrage : **ajuster** (photo entière), **remplir**
  (recadrée si le même sens, sinon côtés flous) ou **remplir avec flou**. Les fonds des thèmes
  préinstallés sont préchargés dans le dossier géré.
- **Cartes** : Accueil, La maison parle, Plan de la maison, Énergie, Courbe 24 h,
  Bilan (les valeurs de la journée et les repères en colonnes), Agenda, Calendrier,
  École - horaires, Finance (cours et bougies des symboles suivis, lus sur l'API
  Yahoo Finance), Caméras,
  Véhicule (charge, batterie, autonomie), Lampes (pastilles cliquables), Prises pilotables,
  Piles, Citation du jour. Chaque carte se règle dans son éditeur, ouvert par le crayon ✎
  de sa ligne dans **Réglages → Cartes** : la page reste affichée en entier à gauche (à ses
  proportions réelles, sur fond gris uni, cartes opaques sans ombres portées), la carte
  éditée est entourée d'un liseré accent et son titre s'affiche en haut ; un clic sur une
  autre carte de la page passe le volet de droite à ses réglages. On y règle le titre masqué,
  les tailles et polices par rôle, la « Taille du texte » qui agit sur tous les textes de la
  carte, l'aimantation aux bords, « Réinitialiser la disposition » et le placement libre des
  éléments en glisser-déposer. Le Plan garde son éditeur plein écran, ouvert par le bouton
  « Modifier le plan » de sa carte pendant la modification. Les titres de carte restent sur
  une ligne et la citation est ajustée à son cadre sans jamais déborder.
- **Clavier tactile** : champ texte et pavé numérique décimal (mêmes unités que le champ),
  fermeture d'un simple clic à côté ; les champs chiffres n'ont pas de flèches.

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
| `web/fonts/` | polices embarquées (woff2) et leurs licences OFL |
| `web/fonds/` | fonds d'écran des thèmes préinstallés (JPEG 1920 × 1080) |
| `photos/` (créé à l'usage) | photos du cadre photo ajoutées depuis le navigateur |

## Le profil (schema 5)

`profil.json` décrit tout ce qui est réglable : `maison`, `theme`, `pages` (grille 20 × 20 ;
`pages_supprimees` garde la trace des pages retirées pour qu'elles ne reviennent pas),
`noms_pages`, `ordre_pages`, `plan` (étages et pièces sur un canevas 1600 × 900 ; `pieces`
reste le RDC des profils existants ; `etages` peut venir des étages HA ; une pièce peut porter
des `angles` coupés), `cartes` (options des cartes), `cameras_ignorees` (caméras retirées à
la main de la page Caméras), `agenda.masquer`, `enfants` (prénom → calendrier d'école),
`energie` (tarifs, heures creuses, `abonnement_jour` = abonnement annuel ÷ 365), `ecran`.

Le thème contient `accent`, `fond`, `fond_couleur`, `fond_alpha`, `carte_couleur`, `image`
(version de `fond.jpg`), `fond_theme` (fond d'écran du thème, `false` = fond uni), `police`,
`taille`, `ombre`, `ombre_durete`, `ombre_etale`, `ombre_decalage`, `ombre_decalage_x`,
`voile`, `voile_couleur`, `bandeau`, `styles`, `socle`, `noel`, `matrix` (pluie Matrix en fond),
`nuit_auto`, `nuit_debut`, `nuit_fin`, `nuit_voile`, `themes`, `theme_actif`.

`ecran` décrit l'écran de veille : `type` (`aucun`, `matrix`, `matrix_accent`, `horloge`,
`photos`), `delai` (secondes sans activité, 5 à 7200), `photos_dossier` (chemin lu sur le
serveur), `photos_duree` (3 à 600 s), `photos_transition` (0 à 10 s), `photos_aleatoire`,
`photos_cadrage` (`ajuster`, `remplir`, `flou`), `conso_entite` (capteur de puissance en W
affiché par l'horloge ; vide = celui de la page Énergie). L'horloge affiche la couleur Tempo
du jour et colore la consommation : vert quand elle est négative (injection), blanc en usage
normal, rouge au-delà de 11 000 W.

Règles qui protègent une installation :

- **clés inconnues préservées** au niveau racine à la fusion : un client ancien n'efface pas
  un réglage récent (les listes `pages` et `plan` sont remplacées en bloc) ;
- les `options` d'une carte sont remplacées en bloc : retirer une option (une police par
  exemple) est bien enregistré ;
- `schema` versionné, `migrer()` idempotent, refus d'un schéma plus récent ;
- écriture atomique (`os.replace`), validation avant écriture ;
- une carte active absente de `ordre` passe à la fin, jamais à la poubelle ;
- le jeton HA n'est **jamais** dans `profil.json` ;
- les photos du cadre photo ne sont jamais supprimées par une mise à jour (le fichier
  `.fonds-precharges.json` évite seulement de recharger un fond de thème retiré à la main).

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
| `GET /fond.jpg`, `GET /fonds/<nom>.jpg` | image de fond de l'utilisateur et fonds des thèmes |
| `GET /fonts/<nom>.woff2` | polices embarquées |
| `GET /photo-vehicule` | photo du véhicule (stockée à côté du profil) |
| `POST /api/fond` | envoi d'une image JPEG (4 Mo max, redimensionnée par le navigateur) |
| `GET /api/ecran/photos` | photos du cadre photo (dossier géré et dossier choisi) |
| `POST /api/ecran/photos/envoyer?nom=…` | ajout d'une photo au dossier géré (25 Mo max) |
| `POST /api/ecran/photos/supprimer` | retrait d'une photo du dossier géré |
| `GET /api/ecran/photo?nom=…&n=…` | image servie au cadre photo |
| `GET /api/maj` | version installée, version publiée (GitHub), état de la mise à jour |
| `POST /api/maj` | lance la mise à jour du code depuis le dépôt |
| `GET /api/maj/commits`, `GET /api/maj/annonce`, `POST /api/maj/annonce/vu` | dernières modifications, annonce de nouvelle version |
| `POST /api/plan/generer` | régénère le plan depuis les pièces HA |
| `POST /api/profil` | fusion du profil (profil ≤ 128 Kio) |
| `POST /api/lampe` | bascule / luminosité / couleur, sur les lampes du plan et les lampes et prises détectées |
| `POST /api/jeton` | change le jeton Home Assistant sans changer d'adresse |
| `POST /api/configurer` | test + enregistrement + démarrage de la session |
| `POST /api/connexion`, `POST /api/deconnexion` | code d'accès |
| `POST /api/code` | définit ou retire le code (haché dans `config.json`) |

Dans « Agenda » et « Calendrier », l'ordre des calendriers cochés est l'ordre de
priorité : le premier coché passe en haut, puis les suivants ; à l'intérieur d'un calendrier,
les événements restent triés par heure. Tout décocher est un choix explicite : plus aucun
calendrier. Les tâches terminées sont barrées et retirées de « La maison parle ».

Énergie : le prix ne vient jamais d'un capteur « tarif actuel » (celui de l'intégration
Tarif EDF retarde d'un jour) ; il est calculé depuis la couleur Tempo et les plages heures
creuses (deux plages possibles), ou lu sur les capteurs HC/HP du fournisseur. L'abonnement du
fournisseur se saisit à l'année dans l'éditeur de la carte Énergie ; le prix journalier
(annuel ÷ 365) est affiché sous le champ et seul ce prix journalier est enregistré
(`energie.abonnement_jour`), pour le calcul du coût. Sans capteur de puissance totale, la
page le dit au lieu d'afficher un montant faux.

Citation : la taille du texte de la carte agit sur la citation comme sur l'auteur ; le cadre
du texte s'agrandit jusqu'à la pièce du dessous (auteur, bouton « Autre ») et le cadre de
l'auteur s'élargit si le nom ne tient pas. Une phrase trop longue est réduite (plancher
12 px), et coupée par « … » seulement si elle ne tient toujours pas.

## Sécurité

- **Sans code d'accès**, le panneau est ouvert à tout le réseau local, comme un interrupteur
  mural. Pour un réseau avec des objets IoT, mets un code : **Réglages → Mise en page → bas du
  volet → Code d'accès** (ou le champ « Code d'accès » de l'assistant au premier démarrage).
  « Se déconnecter » est à côté de « Retirer le code ».
- Le code est stocké haché (PBKDF2, 200 000 itérations), jamais en clair ; le sel est
  aléatoire dans `config.json`, ou dérivé du secret quand le code vient de `PANNEAU_CODE`.
- Cookie `HttpOnly`, `SameSite=Lax`, 30 jours, et `Secure` quand la requête arrive par HTTPS
  (reverse proxy). Chaque session porte un identifiant signé : « Se déconnecter » la révoque
  côté serveur, et cette révocation survit à un redémarrage. Changer le code invalide toutes
  les sessions.
- Les requêtes `POST` doivent venir du panneau : l'en-tête `Origin` (et `Sec-Fetch-Site` quand
  le navigateur l'envoie) est vérifié, et les routes JSON exigent
  `Content-Type: application/json`.
- En-têtes `X-Frame-Options`, `nosniff`, `Referrer-Policy` sur toutes les réponses ;
  `Content-Security-Policy` sur les pages HTML, les redirections et le flux SSE, et une CSP
  `default-src 'none'; sandbox` sur les images qui peuvent porter un contenu choisi
  (`/photo-vehicule`, photo du cadre photo). Les autres réponses JSON et images n'en portent pas.
- Hôtes autorisés : IP, noms courts, `.local`, `.lan`, `.home`, `.ts.net` ; un domaine
  personnalisé s'ajoute avec `JWDB_HOSTS=mon.domaine.fr`.
- Ne pas exposer le panneau sur Internet sans un reverse proxy avec HTTPS. Derrière un proxy,
  ajouter aussi `JWDB_PROXY=1` pour que les essais de code soient comptés par adresse réelle.
- Après 10 essais en 10 minutes, une adresse est bloquée 10 minutes ; 5 essais par minute
  au plus, et 30 par minute tous appareils confondus.

## Mise à jour

Depuis le panneau : **Réglages → Mise en page → Mise à jour** → « Vérifier les mises à jour »
puis « Mettre à jour ». La section indique la version installée (numéro · commit) et, quand
elle existe, la version en ligne (numéro de la dernière étiquette · commit de `main`) ;
« Dernières modifications » liste les commits publiés depuis avec le détail de chacun, et
« Revoir l'annonce » réaffiche la note de version avec le détail des changements. En cas de
succès, le panneau se recharge de lui-même ; le profil et les photos ne sont pas touchés.
Sur une installation Docker faite par `install.sh`, le bouton tire le dépôt puis reconstruit
l'image (service `jwdb-maj.service` de l'hôte) ; sur une installation déjà en place, relancer
`sudo bash /opt/jwdb/install.sh` réécrit ce service. Sans ce service, le panneau remplace
lui-même le code dans le volume (`data/app`) et redémarre, sans reconstruire l'image ; ce code
porte sa date d'installation, l'image la sienne : au démarrage, le plus récent des deux est
celui qui tourne, donc une image reconstruite ensuite reprend la main. Dans les deux cas la
mise à jour exige un clic : le panneau signale les nouveautés, il ne les installe pas seul.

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

Le panneau vise un écran mural tactile (1366 × 768 et plus) : cibles de 44 px minimum,
texte de 12 px minimum, pas de défilement pour les réglages courants, sections de réglages
repliables et sans textes d'explication.

## Licence

**MIT**, voir [LICENSE](LICENSE) : usage, modification et redistribution libres, y
compris commerciales, à condition de garder la mention de copyright et l'absence de
garantie.

Les polices embarquées dans `web/fonts/` sont sous **SIL Open Font License 1.1**
(voir les fichiers `OFL*.txt` et `LICENSE-kosugi-maru.txt` du même dossier) : gratuites,
y compris pour un usage commercial, sans obligation autre que de conserver le texte de
licence avec les fichiers.

Les fonds d'écran de `web/fonds/` sont fournis avec le projet.

## Signaler une faille

Voir [SECURITY.md](SECURITY.md) : avis privé via l'onglet *Security* du dépôt, jamais
d'issue publique. Le document rappelle aussi les réglages recommandés (code d'accès,
pas d'exposition directe sur Internet).
