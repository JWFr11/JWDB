# Installer JWDB (Dashboard) chez soi

Guide pas à pas, pour quelqu'un qui n'a jamais installé de conteneur.
Compter **10 minutes**, dont 2 devant Home Assistant.

> **Version bêta** : tout fonctionne, mais l'interface peut encore bouger.
> Garde une copie du dossier `data/` avant de mettre à jour.

> **Sur Proxmox ?** Suis **[TUTORIEL-PROXMOX.md](TUTORIEL-PROXMOX.md)** : il va de la
> création du conteneur au panneau affiché, avec un script qui fait tout.
> **Déjà dans un conteneur Debian/Ubuntu ?** Une seule commande :
> `curl -fsSL https://raw.githubusercontent.com/JWFr11/JWDB/main/install.sh | bash`

## Ce qu'il faut

- Une machine allumée en permanence : mini PC, Raspberry Pi 4/5, NAS, VM ou conteneur
  Proxmox.
- **Docker** (voir l'étape 1 si tu ne l'as pas encore).
- Home Assistant accessible sur le réseau local, et son adresse IP.
- Un **jeton d'accès longue durée** Home Assistant (créé à l'étape 4).

## 1. Installer Docker

Sur un NAS (Synology, Unraid) ou avec Docker Desktop (Windows, macOS), Docker est déjà là :
passe à l'étape 2.

Sur **Debian, Ubuntu ou un conteneur Proxmox**, ouvre un terminal et lance :

```bash
apt update && apt install -y git curl
curl -fsSL https://get.docker.com | sh
docker --version
```

La dernière ligne doit afficher `Docker version …`. Si la commande n'est pas reconnue,
c'est que l'installation a échoué : relance-la et lis le message.

### Cas d'un conteneur Proxmox (LXC)

Docker a besoin de la fonction **nesting** du conteneur, sinon il refuse de démarrer.
Dans l'interface Proxmox : sélectionne le conteneur → **Options** → **Features** →
coche **nesting** (ou en ligne de commande : `pct set <id> -features nesting=1`), puis
redémarre le conteneur.

Un conteneur Debian 12 ou 13 avec **1 Go de RAM et 8 Go de disque** suffit.

Si le téléchargement de l'image échoue avec une adresse `[2600:…]` et
`network is unreachable`, le conteneur essaie d'utiliser IPv6 sans y avoir accès.
Désactive-le dans le conteneur, puis relance :

```bash
sysctl -w net.ipv6.conf.all.disable_ipv6=1
sysctl -w net.ipv6.conf.default.disable_ipv6=1
sysctl -w net.ipv6.conf.eth0.disable_ipv6=1
```

## 2. Récupérer l'application

```bash
cd ~
git clone https://github.com/JWFr11/JWDB.git
cd JWDB
```

Sans `git`, télécharge l'archive du dépôt (bouton **Code → Download ZIP**) et décompresse-la
dans un dossier, par exemple `~/JWDB`.

## 3. Lancer

Toujours dans le dossier de l'application :

```bash
mkdir -p data
chown -R 1000:1000 data
docker compose up -d --build
```

Le conteneur démarre sur le port **9142**. Pour suivre le démarrage :
`docker compose logs -f` (Ctrl+C pour quitter).

Le conteneur ne tourne **pas en root** : `data/` doit appartenir à l'utilisateur
`1000`. Sur un NAS, remplace `1000:1000` par le propriétaire du dossier, ou règle
`PUID`/`PGID` dans `docker-compose.yml`.

## 4. L'assistant

Ouvre **http://ADRESSE-DE-LA-MACHINE:9142/** depuis un ordinateur du réseau
(par exemple `http://192.168.1.50:9142/`).

1. **Adresse de Home Assistant** : `http://192.168.1.10:8123`
   (l'adresse IP de ta box Home Assistant, pas `localhost`).
   Si le nom `homeassistant.local` fonctionne sur ton réseau, tu peux l'utiliser.
2. **Jeton** : dans Home Assistant → **Profil** (en bas à gauche) → **Sécurité** →
   **Jetons d'accès longue durée** → **Créer un jeton**. Copie la valeur affichée
   (elle ne sera plus jamais visible).
3. **Code d'accès** : 4 caractères minimum, **obligatoire**. Il est demandé à
   chaque écran : sans lui, n'importe qui sur le réseau pourrait commander la maison.
   Il se change ensuite dans **Réglages → Mise en page → bas du volet → Code d'accès**.
4. **Tester et démarrer** : le panneau s'ouvre, déjà rempli avec tes pièces et tes capteurs.

Le jeton est enregistré dans `data/config.json` (droits 600). Il ne sort jamais de la machine.
Sur Windows, un dossier partagé Docker Desktop peut ignorer les droits 600 : le fichier
reste lisible par les autres comptes de la machine hôte.

## 5. Régler

Bouton **Réglages** (la roue en haut à droite), en trois onglets ; le volet s'ouvre toujours
sur **Mise en page**, en haut :

- **Mise en page** : les pages (nom, ordre, ajout, suppression ; crayon pour modifier),
  quelles cartes afficher, où, et leur taille. Glisse pour déplacer, poignée pour
  redimensionner. La palette ajoute une carte ; × la retire. En dessous : la **Connexion**
  (changer de Home Assistant, avec le bouton « Annuler » pour revenir sans rien changer,
  changer le jeton seul), la **Mise à jour** et le **Code d'accès** (« Se déconnecter » à
  côté de « Retirer le code »).
- **Apparence** : thème enregistré (préinstallés ou personnels), fond d'écran du thème,
  image de fond, couleur et opacité de la couleur de fond (voile sur l'image), couleur de
  fond et opacité des cartes, ombre des cartes (intensité, dureté, étalement, décalage
  vertical et horizontal), police globale, taille globale, bandeau de navigation, clavier
  tactile, voile et mode nuit automatique (horaires + intensité + couleur), mode Noël
  (flocons), **écran de veille** (Matrix, Matrix accent, horloge + consommation, cadre
  photo). Les « Styles de texte » se déplient dans Apparence.
- **Cartes** : la liste des cartes de la page : titre, T (masquer le titre), ✎ (modifier la
  carte), × (retirer), « ＋ Ajouter une carte ». ✎ ouvre l'éditeur de la carte : la page
  reste affichée en entier à gauche, à ses proportions réelles (fond gris uni, cartes
  opaques, sans ombres portées), la carte éditée est entourée d'un liseré et son titre
  s'affiche en haut ; un clic sur une autre carte de la page passe le volet de droite à ses
  options. On y règle la carte (taille et polices par rôle, « Taille du texte », aimantation
  aux bords, « Réinitialiser la disposition », placement des éléments) et ses options :
  capteurs et tarifs de l'Énergie (abonnement saisi à l'année, prix journalier converti
  affiché), calendriers et horaires d'école de l'Agenda, lignes personnalisées, sources de
  « La maison parle », seuils et photo du Véhicule, pastilles des piles, etc. Le **Plan**
  reste modifié en plein écran par le bouton « Modifier le plan » affiché sur sa carte
  pendant la modification (glisser une pièce, poignée pour redimensionner, tirer un coin vers
  l'intérieur pour couper l'angle, liste pour choisir le thermomètre, l'humidité et les
  lampes ; « Générer depuis les pièces Home Assistant » construit la grille depuis tes pièces
  HA).

**Enregistrer** persiste dans `data/profil.json`.

## 6. Mettre à jour

Depuis le panneau : **Réglages → Mise en page → Mise à jour**, bouton **Mettre à
jour**. Il compare les versions, installe la nouvelle et redémarre. Au retour, une
fenêtre liste les changements apportés ; le bouton **Dernières modifications**
les montre aussi avant de mettre à jour.

Le panneau télécharge la nouvelle version dans son dossier de données et
redémarre : aucune commande, aucun service à installer sur l'hôte.

À la main, si besoin, dans la console du conteneur. Le dossier dépend de la
façon dont l'application a été installée : chaque commande ci-dessous est un
bloc à copier seul, jamais l'un avec l'autre.

**Installation par le script** (cas courant, dossier `/opt/jwdb`) :

```bash
cd /opt/jwdb && git pull && docker compose up -d --build && git rev-parse --short HEAD > data/commit && chown 1000:1000 data/commit
```

**Installation par un clone fait à la main** dans le dossier personnel :

```bash
cd ~/JWDB && git pull && docker compose up -d --build && git rev-parse --short HEAD > data/commit && chown 1000:1000 data/commit
```

Pour retrouver le dossier d'une installation : `docker compose ls` affiche le
chemin de chaque projet. Une erreur `not a git repository` signifie simplement
que tu n'es pas dans le bon dossier.

`data/` n'est jamais écrasé : profil, thème et configuration survivent aux mises à jour.

## Sauvegarder

Copie le dossier **`data/`** (il contient `profil.json`, `config.json` et `fond.jpg`).
Pour restaurer : remets `data/` à sa place et relance `docker compose up -d`.

## Dépannage

| Symptôme | Cause probable | Solution |
|---|---|---|
| `docker: command not found` | Docker pas installé | refais l'étape 1 |
| Le conteneur redémarre sans arrêt | `data/` n'appartient pas à `1000` | `chown -R 1000:1000 data` puis `docker compose up -d` |
| Build en échec sur une adresse `[2600:…]` | IPv6 sans accès réseau | désactive IPv6 (étape 1, Proxmox) |
| « Rien ne répond à cette adresse » | mauvaise IP ou HA éteint | vérifie l'IP et le port `8123` ; teste `http://IP:8123` dans le navigateur |
| « Jeton refusé » | jeton expiré ou mal copié | recrée un jeton, puis Réglages → Mise en page → Connexion → Changer de Home Assistant (ou saisis le nouveau jeton dans le champ « Jeton d'accès »). Si l'adresse change, saisis à nouveau le jeton |
| « Ce n'est pas Home Assistant » | mauvais port | l'adresse se termine souvent par `:8123` |
| Page blanche / connexion refusée | port 9142 déjà utilisé | change `"9142:9142"` en `"9143:9142"` dans `docker-compose.yml`, puis `docker compose up -d` |
| Le panneau est figé | HA injoignable | `docker compose logs` ; le panneau reprend seul au retour de HA |
| Code d'accès perdu | - | supprime `data/config.json` (et `PANNEAU_CODE` s'il est défini) puis relance : l'assistant redemande tout |
| HTTPS auto-signé | certificat non reconnu | utilise `http://` sur le réseau local, ou un certificat valide |

## Sans Docker

```bash
python3 -m pip install --user websockets
python3 panneau.py --host 0.0.0.0 --port 9142
```

Un service systemd est fourni (`panneau.service`) : adapte `User`, `WorkingDirectory`
et les chemins, puis `sudo cp panneau.service /etc/systemd/system/ &&
sudo systemctl enable --now panneau`.

## Sécurité

Le panneau demande un **code d'accès dès l'installation** : il commande la maison
(lampes, prises) et donne accès aux caméras. Cinq essais par minute sont acceptés,
puis l'adresse est bloquée dix minutes après dix essais.

Le port 9142 est publié sur toutes les interfaces de la machine. Ne l'expose pas sur
Internet sans un reverse proxy avec HTTPS et authentification. Derrière un proxy, ajoute
`JWDB_PROXY=1` pour que les essais de code soient comptés par l'adresse réelle du client.
