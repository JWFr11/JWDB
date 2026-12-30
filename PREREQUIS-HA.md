# JWDB : ce qu'il faut dans Home Assistant

Pour chaque carte du panneau : les entités et intégrations nécessaires côté Home
Assistant, et ce qui disparaît quand elles manquent.

---

## 1. Ce que JWDB demande à Home Assistant, en général

| Élément | Obligatoire | Remarque |
|---|---|---|
| URL de Home Assistant | oui | saisie dans l'assistant de démarrage (ou `HA_URL` en préconfiguration) |
| Jeton d'accès longue durée | oui | créé dans Home Assistant, saisi dans l'assistant ; conservé dans `data/config.json` (droits 600) |
| Droit de **lecture** sur les états | oui | suffit pour afficher toutes les cartes |
| Droit d'**appeler des services** | non | nécessaire pour allumer/éteindre une lampe (`/api/lampe`) et pour interroger la prévision Solcast (`solcast_solar.query_forecast_data`) ; un jeton « lecture seule » désactive ces fonctions |
| Zones (pièces) déclarées | recommandé | sans zones : pas de plan, pas de pièce affichée sur les cartes |
| Entités bien nommées | recommandé | la découverte s'appuie sur les mots-clés (voir plus bas) |

Aucune intégration personnalisée n'est installée par le panneau : il lit ce qui existe
déjà. Tout ce qui n'est pas détecté fait simplement disparaître la carte correspondante
(ou l'affiche en « partiel »).

---

## 2. Vue d'ensemble, carte par carte

Légende : **Obligatoire** = sans ça la carte ne sert à rien · **Confort** = améliore
nettement · **Option** = enrichit si présent.

| Carte | Ce qu'il faut dans HA | Intégration typique | Niveau |
|---|---|---|---|
| **Accueil** | 1 `weather.*` ; `light.*` ; entités Tempo | Météo-France, Hue/Zigbee, RTE Tempo | Confort (météo ou Tempo suffit) |
| **Plan de la maison** | zones + `light.*` (et `switch.*`) par pièce + `sensor` température/humidité par pièce | Zigbee (ZHA/Z2M), Hue, capteurs Matter | Confort (partiel sans zones) |
| **Énergie / Courbe / Bilan** | 1 `sensor` de **puissance** (W) ; solaire (W) et prévisions en option ; tarifs en option | Linky/Enedis, Shelly, Tuya, prises Zigbee, Solcast | **Obligatoire** (puissance) |
| **Agenda / Calendrier** | ≥ 1 `calendar.*` | Google Agenda, CalDAV, calendrier local | **Obligatoire** |
| **École** | calendriers dont le nom contient `ecole`, `école`, `emploi`, `school` ou `pronote` | Google Agenda partagé, Pronote | Option |
| **Devoirs** | capteurs dont l'`entity_id` contient `pronote` | Pronote (HACS) | Option |
| **La maison parle** | au moins un de : véhicule, `calendar.*` ; + capteurs de pile | véhicule connecté, Google Agenda, Zigbee | Confort |
| **Véhicule** | un appareil portant **à la fois** un capteur de batterie et un indicateur de charge ; autonomie en option | MG iSMART (HACS), Tesla, Kia/Hyundai | Option |
| **Lampes** | `light.*` | Hue, Zigbee, Wi-Fi | Option |
| **Prises** | `switch.*` dont le nom contient `prise`, `plug`, `socket`, `interrupteur` ou `lampe` | Shelly, Tuya, Zigbee | Option |
| **Caméras** | `camera.*` | Reolink, Frigate, caméra générique | Option |
| **Finance** | rien dans Home Assistant : les symboles suivis se choisissent dans l'éditeur de la carte, les cours viennent de l'API Yahoo Finance (accès Internet) | - | Toujours disponible |
| **Piles** | capteurs de pile (`device_class: battery`) | Zigbee, Matter/Thread, appareils Wi-Fi | Option |
| **Citation du jour** | **rien** : liste embarquée dans le panneau | - | Toujours disponible |

### Minimum vital pour que le panneau ait du sens

1. une station météo (`weather.*`) ;
2. un calendrier (`calendar.*`) ;
3. un capteur de puissance (W) pour l'énergie ;
4. quelques lampes (`light.*`).

Avec ces quatre familles, l'accueil, l'agenda, l'énergie et le plan fonctionnent.

---

## 3. Détail par carte

### Accueil
Carte composite, sans entité propre. Elle assemble :
- la **météo** (`weather.*` : température, condition, vent) ;
- l'heure et la date (navigateur) ;
- **Tempo** si présent (couleur du jour et de demain) ;
- le nombre de **lampes allumées** (`light.*`).

Statut « ok » dès qu'une météo **ou** Tempo est détecté.

### Plan de la maison
- les **zones** de Home Assistant (Paramètres → Zones) deviennent les pièces ;
- dans chaque pièce : `light.*` et `switch.*` pour les pastilles cliquables (la génération
  automatique ne prend que les lampes ; les prises s'ajoutent à la main dans l'éditeur),
  `sensor` de température et d'humidité pour les valeurs affichées ;
- une pièce sans capteur reste affichable, mais vide.
- Cliquer une pastille appelle `light.turn_on` / `light.turn_off` (ou `switch.*` pour une
  prise) : nécessite un jeton autorisé aux services.

### Énergie, Courbe, Bilan
Une seule famille est indispensable : un **capteur de puissance en watts**.

| Rôle | Entité attendue | Exemple |
|---|---|---|
| Consommation instantanée | `sensor` avec `device_class: power` | `sensor.prise_linky_puissance` |
| Production solaire | `sensor` `power` dont le nom contient `solaire`, `solar`, `pv` | `sensor.onduleur_puissance` |
| Prévision du jour | `sensor` `energy` contenant `previsions_pour_aujourd_hui` (le sélecteur ne règle que le jour ; demain est détecté automatiquement) | Solcast |
| Tarifs Tempo | entités `tarif_bleu_creuses`, `jours_restants_bleu`, etc. | RTE Tempo |

Le panneau **intègre la puissance** pour reconstituer les kWh horaires : un capteur
d'énergie (kWh) seul donne un statut « partiel » (pas de courbe ni d'instantané).
Deux plages d'heures creuses sont configurables (par exemple 22 h - 6 h et 12 h - 14 h) ;
elles servent au coût et au tarif « en ce moment ».

### Agenda / Calendrier
Au moins un `calendar.*`. Le panneau lit les événements par l'API REST (`/api/calendars`).
Les calendriers sont sélectionnables un par un dans **Réglages → Cartes → ✎ Agenda** (ou
d'un clic sur la carte Agenda pendant une modification).

### École et Devoirs
- **École** : un calendrier dédié dont le nom contient `ecole`, `école`, `emploi`,
  `school` ou `pronote` (sinon la carte est « partiel »). La carte lit ensuite le
  calendrier associé à chaque enfant dans **Réglages → Cartes → ✎ Agenda →
  Horaires d'école** : c'est ce mapping qui fait foi, pas le nom seul.
- **Devoirs** : capteurs Pronote (`sensor.pronote_*`), intégration Pronote (HACS).
  La carte affiche le nombre de devoirs et la moyenne par enfant.

### La maison parle
Aucune entité obligatoire, mais la carte est vide sans au moins une source :
- **véhicule** : capteur de batterie + indicateur de charge du même appareil ;
- **prochain rendez-vous** : `calendar.*` ;
- **piles faibles** : capteurs de pile (voir carte Piles) ;
- **citation du jour** : liste embarquée, rien à installer.

Les lignes personnalisées acceptent n'importe quelle entité (`{nom} : {valeur} {unite}`).

### Météo
Un `weather.*` : température, condition, vent, humidité.

### Tempo
Entités produites par l'intégration Tempo :
- couleur du jour (`..._couleur_actuelle` ou `tarif_tempo_couleur_aujourd_hui`) ;
- couleur de demain (`..._prochaine_couleur`) ;
- jours restants par couleur ;
- tarifs heures creuses / pleines par couleur.

Sans capteur de couleur, la carte passe en « partiel ».

### Véhicule
Carte dédiée : photo (ou silhouette par défaut), niveau de batterie en gros, jauge avec
repère de l'objectif, état de charge et plage programmée. La photo est posée **au-dessus**
du fond de la carte : un PNG détouré garde ses couleurs, sans voile ni rectangle noir
(l'upload conserve la transparence ; une photo classique est convertie en JPEG).
La jauge est colorée par **seuils réglables** (défaut 20 % / 50 %) : rouge, jaune, vert. Elle se met à l'échelle de la
carte (police et blocs suivent largeur **et** hauteur) et s'ajoute depuis ⚙ → Cartes.

Les capteurs mal reconnus se corrigent dans **⚙ → Cartes → ✎ Véhicule** : un
sélecteur par rôle (niveau, autonomie, statut, puissance, pistolet, début, fin, objectif,
mode) et une photo (réduite à 1000 px, stockée dans le profil). **Les mêmes capteurs
alimentent la ligne de « La maison parle »** : un seul réglage pour les deux.

La découverte cherche un **appareil** qui expose à la fois :
- un `sensor` `device_class: battery` (niveau de batterie) ;
- un `binary_sensor` de charge (`charging`, `charge`, `plug`).

L'autonomie (capteur de distance en km) est optionnelle. Un simple capteur de pile ne
fait pas un véhicule.

Sont repris en plus, s'ils existent (recherche par nom, sans configuration) :

| Rôle | Entité | Exemple |
|---|---|---|
| Début de la charge programmée | `time` contenant `programm` + `charge` + `debut` | `time.vehicule_debut_de_la_charge_programmee` |
| Fin de la charge programmée | `time` contenant `programm` + `charge` + `fin` | `time.vehicule_fin_de_la_charge_programmee` |
| Puissance de charge | `sensor` contenant `puissance_de_charge` | `sensor.vehicule_puissance_de_charge` |
| Statut détaillé | `sensor` contenant `statut_de_la_recharge` | `sensor.vehicule_statut_de_la_recharge` |

La ligne de « La maison parle » affiche alors : niveau, état réel (en charge / charge
programmée / branchée / non branchée / terminée), l'objectif de remplissage
(« en charge → 80 % », lu sur `soc_cible` ou sur l'heure de fin si le mode est
`until_scheduled_time`), la puissance quand la charge est active, et la plage horaire
programmée (« 22:00 - 06:00 »). L'icône suit l'état : éclair **vert qui pulse lentement**
en charge, horloge si charge programmée, prise sinon.

### Lampes, Prises, Caméras
Une entité du domaine correspondant suffit : `light.*`, `switch.*`, `camera.*`.
Les cartes Lampes et Prises affichent un bouton par appareil : un appui allume ou
éteint, un appui long ouvre le réglage (luminosité, couleur, blanc) comme sur le plan.
Pour les prises, le nom doit contenir `prise`, `plug`, `socket`, `interrupteur` ou
`lampe` ; les noms contenant `slzb`, `zigbee2mqtt`, `reprise`, `routeur` ou `box` sont
écartés (bruit technique).

Une caméra `camera.*` détectée dans Home Assistant se pose seule sur la page Caméras, à la
première case libre, y compris une caméra ajoutée après l'installation. Une carte retirée à
la main (×) n'est pas reposée ; la case de la caméra dans **Réglages → Cartes** de la page
Caméras la remet. Sans caméra, la page le dit et peut être supprimée.

### Piles
Tous les capteurs `device_class: battery`, triés du plus faible au plus chargé.
- les **batteries de traction** des véhicules sont exclues ;
- les entités sans niveau lisible (`unavailable`, `unknown`) sont ignorées ;
- noms nettoyés des suffixes « Batterie / Battery level » ;
- seuil d'alerte réglable (20 % par défaut) dans Réglages → Cartes → ✎ Piles.

### Citation du jour
Aucune exigence : 110 citations françaises sont embarquées dans le panneau, choisies par
la date. Fonctionne sans réseau et sans Home Assistant.

---

## 4. Intégrations non standard (facultatives)

Sans elles, seule la carte concernée disparaît : le reste du panneau fonctionne.

| Élément | Dépendance | Impact si absent |
|---|---|---|
| **Tempo** | intégration RTE Tempo (France) | couleurs Tempo de l'accueil et du calendrier vides |
| **Pronote** | intégration Pronote (HACS) | pas de carte Devoirs |
| **Solcast** | intégration Solcast (HACS) | pas de prévision solaire (le reste de l'énergie fonctionne) |
| **Véhicule électrique** | intégration du véhicule (MG iSMART, Tesla, Kia…, HACS) | pas de carte Véhicule ni de ligne véhicule |
| **École** | calendriers scolaires nommés | carte École vide |
| **Piles** | appareils à pile remontant leur niveau | carte Piles vide |
| **Finance** | accès Internet vers l'API Yahoo Finance | ni cours ni bougies |

Tout le reste (météo, agenda, lampes, prises, caméras, énergie, piles, citation)
repose sur des domaines standard de Home Assistant.

---

## 5. Vérifier ce qui est détecté

1. **Réglages → Cartes → Choisir des cartes** liste les cartes possibles. Pour le statut
   détaillé de chaque carte (`ok`, `partiel`, `non`) et la raison (« 19 capteur(s) de
   puissance, … »), lancer `decouvrir.py`.
2. `decouverte.json` est un **export statique** de la sonde `decouvrir.py` : le serveur
   ne le met pas à jour. Pour un diagnostic frais, relancer `decouvrir.py --out decouverte.json`.
3. Le panneau relit Home Assistant au démarrage puis toutes les 60 s : après un ajout
   d'intégration, attends une minute ou redémarre le conteneur.

