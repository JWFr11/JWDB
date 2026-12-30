# Installer JWDB (Dashboard) sur Proxmox, pas à pas

Ce guide part de zéro : un serveur Proxmox allumé, rien de plus. À la fin, le
panneau s'ouvre dans un navigateur et affiche ta maison.

Deux méthodes, au choix :

- **la méthode rapide** : un script fait tout, deux commandes à taper ;
- **la méthode détaillée** : chaque étape à la main, avec l'explication de
  chaque commande.

Compter 5 minutes avec le script, 15 minutes à la main.

> **Version bêta** : le panneau fonctionne, mais l'interface peut encore
> changer. Garde une copie du dossier `data/` avant chaque mise à jour.

---

## 1. Ce qu'il faut avant de commencer

- Un serveur **Proxmox VE** (7, 8 ou 9) accessible depuis ton navigateur.
- **Home Assistant** qui tourne sur ton réseau, et son adresse IP
  (par exemple `http://192.168.1.10:8123`).
- L'adresse IP de ta box (la « passerelle »), souvent `192.168.1.1`.
- Une adresse IP **libre** à réserver au panneau, par exemple `192.168.1.50`.
  Pour vérifier qu'elle est libre : ouvre un terminal sur ton PC et tape
  `ping 192.168.1.50`. « Délai d'attente dépassé » signifie qu'elle est libre.

Le panneau a besoin de très peu : 1 cœur, 1 Go de mémoire, 8 Go de disque.

---

## 2. Méthode rapide : le script

Le script crée le conteneur, installe Docker, récupère l'application et la
démarre. Il ne touche à rien d'autre sur ton serveur.

**a.** Ouvre une console sur le serveur Proxmox (icône **>_** en haut à droite
de l'interface, ou en SSH). Tu es connecté en `root`.

**b.** Télécharge et lance le script :

```bash
curl -fsSL https://raw.githubusercontent.com/JWFr11/JWDB/main/scripts/jwdb-proxmox.sh \
  -o /root/jwdb-proxmox.sh && bash /root/jwdb-proxmox.sh
```

Ce que fait cette commande : `curl` télécharge le script depuis GitHub et
l'écrit dans `/root/jwdb-proxmox.sh` ; le `&&` enchaîne avec `bash`, qui
l'exécute. Rien n'est installé à ce stade : le script pose d'abord ses
questions.

**c.** Il pose cinq questions, en proposant chaque fois la valeur qui correspond
à ton installation (Entrée accepte la proposition) :

```
   Numéro du conteneur [220] : 220
   Adresse IP du panneau (réseau 192.168.1.0/24) [192.168.1.50] : 192.168.1.50
   Passerelle (box, routeur ou pare-feu) [192.168.1.1] : 192.168.1.1
   Serveur DNS [192.168.1.1] : 192.168.1.1
   Mot de passe root du conteneur (Entrée = aléatoire) :
```

- **Numéro du conteneur** : celui que Proxmox proposerait, ou le tien si tu
  numérotes déjà tes conteneurs.
- **Adresse IP** : le script propose la première adresse libre qu'il trouve
  dans ton réseau.
- **Passerelle** : celle de ton serveur Proxmox, donc ta box, ton routeur ou
  ton pare-feu selon ton architecture.
- **DNS** : la passerelle par défaut. Garde-la si elle fait résolveur DNS
  (c'est le cas des box) ; un DNS public comme `9.9.9.9` peut être bloqué par
  ton routeur : le script le vérifie et retombe sur la passerelle le cas
  échéant.
- **Mot de passe root** : celui de la console Proxmox du conteneur. Entrée =
  mot de passe aléatoire, affiché à la fin.

Il affiche ensuite un récapitulatif et demande confirmation. Puis il travaille
seul deux à trois minutes : téléchargement du modèle Debian, création du
conteneur, installation de Docker, construction de l'application. À la fin :

```
✔ JWDB tourne dans le conteneur 220.

   Adresse à ouvrir depuis un autre appareil :

       http://192.168.1.50:9142/

   Mot de passe root du conteneur (console Proxmox) : xxxxxxxxx
```

Note ce mot de passe : il ne sert qu'à ouvrir la console Proxmox du conteneur.
Passe ensuite à la **section 4** (configurer le panneau).

> Si le dépôt n'est pas accessible en public, le script s'arrête en disant que
> le téléchargement est impossible. Utilise alors la méthode détaillée
> ci-dessous, avec le repli ZIP à l'étape 3.5.

---

## 3. Méthode détaillée : à la main

### 3.1 Télécharger le modèle Debian 13

1. Dans Proxmox, clique sur ton serveur dans la colonne de gauche.
2. Ouvre **local** (sous « Datacenter ») → onglet **CT Templates**.
3. Bouton **Templates** en haut → choisis `debian-13-standard` →
   **Download** → **Download** encore.
4. Attends la fin du téléchargement (environ 120 Mo). Le modèle apparaît dans
   la liste.

### 3.2 Créer le conteneur

1. Bouton **Create CT** en haut à droite.
2. **General** :
   - CT ID : laisse celui proposé (par exemple `216`) ;
   - Hostname : `jwdb` ;
   - Password : un mot de passe pour la console du conteneur (garde-le) ;
   - laisse les autres cases telles quelles.
3. **Template** : Storage `local`, Template `debian-13-standard_…`.
4. **Disks** : Disk size **8** Go, le reste par défaut.
5. **CPU** : 1 core.
6. **Memory** : 1024 Mo, swap 512 Mo.
7. **Network** :
   - Bridge : `vmbr0` ;
   - IPv4 : **Static**, adresse `192.168.1.50/24` (ton adresse libre),
     Gateway `192.168.1.1` (ta box) ;
   - IPv6 et DNS : laisse par défaut.
8. **Confirm** → **Finish**. Le conteneur apparaît, arrêté.

### 3.3 Autoriser Docker dans le conteneur

Docker refuse de démarrer sans une option appelée **nesting** :

1. Sélectionne le conteneur `jwdb` → onglet **Options**.
2. Double-clique sur **Features**.
3. Coche **nesting** et **keyctl**, puis **OK**.
4. Bouton **Start** en haut à droite.

> Sans cette case, `docker compose` s'arrêtera plus loin avec
> `operation not permitted` ou un message parlant de `nesting`.

### 3.4 Installer Docker

1. Sélectionne le conteneur → **Console** (ou bouton **>_ Console**).
2. Connecte-toi avec `root` et le mot de passe de l'étape 3.2.

```bash
apt update && apt install -y git curl
```

Ce que ça fait : `apt update` met à jour la liste des logiciels disponibles ;
`apt install` installe `git` (pour récupérer l'application) et `curl` (pour
télécharger). Le `&&` enchaîne les deux seulement si la première réussit.

```bash
curl -fsSL https://get.docker.com | sh
```

Ce que ça fait : `curl` télécharge le script d'installation officiel de Docker
(`-fsSL` : silencieux, mais affiche les erreurs) ; le `|` envoie ce texte à
`sh`, qui l'exécute. Compter 30 à 60 secondes et beaucoup de lignes.

```bash
docker --version
```

Ce que ça fait : affiche la version installée, par exemple
`Docker version 29.10.2, build …`. Si tu lis `command not found`, l'installation
a échoué : relance la commande `curl … | sh` et lis le message d'erreur.

### 3.5 Récupérer l'application

```bash
cd ~
git clone https://github.com/JWFr11/JWDB.git
cd JWDB
```

Ce que ça fait : `cd ~` revient dans le dossier personnel de `root` ; `git
clone` télécharge une copie de l'application dans un dossier `JWDB` ; `cd JWDB`
entre dans ce dossier. Toutes les commandes suivantes se lancent depuis là.

Si le téléchargement échoue (erreur `Repository not found`), prends l'archive
depuis GitHub (**Code → Download ZIP**), transfère-la au conteneur (conteneur →
**Resources** → **Upload**), puis dans la console :

```bash
apt install -y unzip
unzip /root/JWDB-main.zip -d /root
mv /root/JWDB-main /root/JWDB
cd /root/JWDB
```

Ce que ça fait : `apt install unzip` installe l'outil de décompression ;
`unzip` décompresse l'archive dans `/root` ; `mv` renomme le dossier obtenu en
`JWDB` ; `cd` y entre.

### 3.6 Démarrer le panneau

```bash
mkdir -p data
chown -R 1000:1000 data
docker compose up -d --build
```

Ce que ça fait, ligne par ligne :

- `mkdir -p data` crée le dossier où vivent les réglages (`-p` : ne proteste
  pas s'il existe déjà) ;
- `chown -R 1000:1000 data` donne ce dossier à l'utilisateur `1000`, celui
  sous lequel tourne l'application. **Sans cette ligne**, le conteneur
  redémarre en boucle avec « /data n'est pas inscriptible par 1000:1000 » ;
- `docker compose up -d --build` construit l'image (`--build`) puis démarre
  l'application en arrière-plan (`-d`, détaché : la console reste utilisable).
  Compter 30 secondes la première fois.

```bash
docker compose ps
```

Ce que ça fait : liste le conteneur de l'application. La colonne STATUS doit
afficher `Up … (healthy)`. Si tu lis `Restarting`, regarde les messages :

```bash
docker compose logs --tail 30
```

Ce que ça fait : affiche les 30 dernières lignes de journal de l'application.

---

## 4. Configurer le panneau

Sur ton PC, ouvre dans un navigateur :

```
http://192.168.1.50:9142
```

(remplace par l'adresse choisie à l'étape 2 ou 3.2). La page **Bienvenue**
s'affiche.

1. **Adresse de Home Assistant** : `http://192.168.1.10:8123` (l'adresse IP de
   Home Assistant, pas `localhost`).
2. **Jeton d'accès longue durée** : dans Home Assistant, clique sur ton nom
   (en bas à gauche) → onglet **Sécurité** → tout en bas **Jetons d'accès
   longue durée** → **Créer un jeton** → donne-lui un nom (`panneau`) →
   **Créer**. Copie la longue suite de caractères affichée : elle ne sera plus
   jamais visible ensuite.
3. **Code d'accès** : 4 caractères minimum, **obligatoire**. C'est lui qui
   empêche un invité, un objet connecté ou un voisin sur le Wi-Fi d'ouvrir le
   panneau et de commander la maison. Note-le.
4. **Tester et démarrer**. Le panneau s'ouvre après une à deux secondes, déjà
   rempli avec tes pièces, tes capteurs et tes calendriers.

Si un message d'erreur apparaît :

| Message | Ce qu'il faut faire |
|---|---|
| « Adresse invalide » | l'adresse doit commencer par `http://` ou `https://` |
| « Rien ne répond à cette adresse » | Home Assistant est éteint, ou l'adresse est fausse : ouvre `http://192.168.1.10:8123` dans le navigateur |
| « Jeton refusé » | le jeton est mal copié ou supprimé : recrée-le et recolle-le |
| « Ce n'est pas Home Assistant » | mauvais port : l'adresse se termine presque toujours par `:8123` |

---

## 5. Utiliser le panneau

- Ouvre `http://192.168.1.50:9142` sur l'écran mural, une tablette ou un
  téléphone, puis ajoute-le aux favoris.
- La roue en haut à droite ouvre les **Réglages**, qui s'ouvrent sur **Mise en
  page**, en trois onglets : **Mise en page** (pages, cartes, leur place,
  connexion, mise à jour, code d'accès), **Apparence** (thèmes, fonds d'écran,
  écran de veille, ambiance, nuit, Noël) et **Cartes** (la liste des cartes de la
  page ; le crayon ✎ ouvre l'éditeur d'une carte : énergie, agenda, horaires
  d'école, plan…).
- **Enregistrer** garde tout dans `data/profil.json`, sur le conteneur.

---

## 6. Mettre à jour

Le plus simple : dans le panneau, **Réglages → Mise en page → Mise à jour**,
bouton **Mettre à jour**. Il compare la version installée à la dernière publiée,
puis installe et redémarre tout seul. Compte une à deux minutes, le panneau
revient de lui-même.

Le panneau télécharge la nouvelle version dans son dossier de données, puis
redémarre : rien à installer sur l'hôte, aucune commande à retenir.

Avant de mettre à jour, **Dernières modifications** montre ce qui va changer.
Après, une fenêtre récapitule ce qui a été installé, avec la case **Ne plus
afficher cette annonce** ; **Revoir l'annonce** la rouvre quand tu veux.

Si le bouton affiche une commande à lancer, ou si tu préfères la main :

Dans la console du conteneur, le dossier dépend de la méthode d'installation.
Copie **un seul** des deux blocs, selon le cas.

Installation par le script (le plus courant, dossier `/opt/jwdb`) :

```bash
cd /opt/jwdb && git pull && docker compose up -d --build && git rev-parse --short HEAD > data/commit && chown 1000:1000 data/commit
```

Clone fait à la main (dossier `/root/JWDB`) :

```bash
cd /root/JWDB && git pull && docker compose up -d --build && git rev-parse --short HEAD > data/commit && chown 1000:1000 data/commit
```

Si `cd` répond « No such file or directory », le dossier n'est pas celui-là :
`docker compose ls` donne le chemin exact de chaque projet.

Ce que ça fait : `cd` va dans le dossier de l'application ; `git pull`
récupère la dernière version ; `docker compose up -d --build` reconstruit et
redémarre ; la fin de la ligne note le commit installé dans `data/commit`, que
lit la section Mise à jour pour afficher la bonne version. Le dossier `data/`
n'est jamais touché : profil, thème et code d'accès survivent.

Si l'installation a été faite avec le script, une seule commande suffit :

```bash
bash /opt/jwdb/install.sh
```

Ce que ça fait : le script reconnaît une installation existante, récupère la
dernière version et redémarre, sans rien effacer.

---

## 7. Sauvegarder

Tout tient dans `data/` (profil, configuration, jeton, image de fond). Deux
façons :

- **Proxmox** : conteneur → **Backup** → **Backup now**. Sauvegarde complète,
  la plus simple à restaurer.
- **À la main** : `docker cp jwdb:/data /root/sauvegarde-jwdb`, ce que ça fait :
  copie le dossier `data` de l'application vers `/root/sauvegarde-jwdb` sur la
  machine. Copie ensuite ce dossier sur ton PC.

---

## 8. En cas de problème

| Symptôme | Cause | Solution |
|---|---|---|
| `docker: command not found` | Docker pas installé | refais l'étape 3.4 |
| Le conteneur redémarre sans arrêt | `data/` n'appartient pas à `1000` | `chown -R 1000:1000 data` puis `docker compose up -d` |
| Build en échec sur une adresse `[2600:…]` | le conteneur tente l'IPv6 sans y avoir accès | `sysctl -w net.ipv6.conf.all.disable_ipv6=1`, idem `default` et `eth0`, puis relance le build |
| `operation not permitted` au démarrage | nesting non activé | Options → Features → cocher nesting (étape 3.3) |
| Page blanche, connexion refusée | le port 9142 est déjà pris | change `"9142:9142"` en `"9143:9142"` dans `docker-compose.yml`, puis `docker compose up -d` et ouvre `http://IP:9143` |
| Le panneau est figé | Home Assistant injoignable | `docker compose logs` ; le panneau repart seul quand HA revient |
| Code d'accès perdu | - | `cd /root/JWDB && rm data/config.json && docker compose restart` puis rouvre le panneau : l'assistant redemande tout (le profil est conservé) |
| Changer l'adresse IP | - | conteneur → **Network** → double-clic sur `eth0` → nouvelle adresse → **Reboot** |

---

## 9. Sécurité, en trois phrases

- Le panneau **commande la maison** : garde le code d'accès et ne le mets pas
  sur un réseau que tu ne contrôles pas (Wi-Fi public, réseau d'invités).
- **Ne l'ouvre jamais sur Internet** (pas de redirection de port sur la box).
  Pour un accès à distance, passe par un VPN (Tailscale, WireGuard) : le
  panneau accepte les noms `*.ts.net`. Derrière un reverse proxy HTTPS, ajoute
  `JWDB_PROXY=1` au fichier `.env` : les essais de code sont alors comptés par
  l'adresse réelle du visiteur.
- Le jeton Home Assistant reste sur le conteneur, dans `data/config.json`
  (droits `600`). Il n'est jamais envoyé au navigateur ; les images de caméra
  passent par le serveur.
