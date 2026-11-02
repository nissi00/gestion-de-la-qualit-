# Tech Process — guide technique du pilote

La série 0.2.x ajoute la construction et la distribution automatiques du client Windows. La configuration détaillée de ce circuit figure dans [UPDATE_AUTOMATIQUE.md](UPDATE_AUTOMATIQUE.md). Ce guide conserve les procédures de développement, de service central et de sauvegarde.

## Installation

Python 3.11+ 64 bits, testé avec Python 3.12 et PySide6 6.10.1. Ouvrir un terminal dans le dossier contenant les sources :

```bash
python -m venv .venv
# Windows : .venv\Scripts\activate
# Linux/macOS : source .venv/bin/activate
python -m pip install -r requirements.txt
python app.py --demo
```

Les sources `app.py`, `core.py`, `transport.py`, `widgets.py`, `ui.py`, `version.py` doivent rester ensemble. Le service seul utilise la bibliothèque standard et ne charge pas Qt.

## Architecture et réseau interne

Interface native PySide6 sur les postes ; API JSON Python sur une machine centrale ; SQLite et documents sur le disque local de cette machine. Aucune page web, aucun hébergeur externe ni domaine public requis. Le démonstrateur lance le service sur `127.0.0.1`, sur un port libre. Le mode partagé lance un service distinct qui reste actif indépendamment des fenêtres des utilisateurs.

Créer une installation séparée de la démonstration, sans `--demo`. Initialiser le premier compte sur le serveur :

```bash
python app.py --serve --data-dir "C:\TechProcessData" --init-admin
```

L'identifiant, le nom et le mot de passe (12 caractères minimum) sont demandés. Arrêter ce service local avec Ctrl+C, puis lancer le mode réseau avec les certificats fournis par l'informatique :

```bash
python app.py --serve --data-dir "C:\TechProcessData" --host 0.0.0.0 --port 8765 --cert "C:\Certificats\serveur.crt" --key "C:\Certificats\serveur.key"
```

Une écoute réseau non locale sans certificat et clé est refusée. Le certificat doit couvrir le nom DNS ou l'IP utilisé par les clients. Limiter le port aux postes autorisés sur le réseau interne, avec un compte de service et des autorisations disque adaptés. Le prestataire doit prévoir démarrage automatique, supervision, mises à jour et sauvegardes. Ce serveur pilote n'est pas destiné à être exposé directement à Internet.

Connexion d'un poste (adresse fictive à adapter) :

```bash
python app.py --server "https://processus-interne:8765" --ca-file "C:\Certificats\autorite-interne.crt"
```

`--ca-file` est facultatif si la chaîne du certificat est déjà reconnue par le contexte TLS Python du poste. Aucune option ne désactive la validation des certificats. Aucun identifiant ni jeton n'est enregistré sur disque. Un raccourci peut contenir l'adresse et le chemin du certificat. Les nouveaux comptes et espaces se créent dans l'interface après connexion en administrateur.

## Exécutables Windows

Sur un poste Windows avec Python 64 bits, lancer **CONSTRUIRE_EXE_WINDOWS.bat**. Il construit deux dossiers avec PyInstaller :

- `dist\TechProcess\TechProcess.exe` : interface, démo par défaut ou `--server ...` dans un raccourci.
- `dist\TechProcessServeur\TechProcessServeur.exe` : console pour le service et l'initialisation.

Distribuer les dossiers complets et conserver les informations de licence Qt/PySide6 associées aux composants. Référence des licences : https://doc.qt.io/qtforpython-6/licenses.html . Les sources de l'application sont fournies pour l'utilisation et l'adaptation internes.

Le circuit automatique construit également `TechProcessDemarrer.exe` et l'outil d'administration `TechProcessPublication.exe`. La cible stable de Toolhub devient le lanceur. Il copie chaque version vérifiée dans `%LOCALAPPDATA%\TechProcess\versions`, en dehors des bases et documents. Le paquet d'installation d'une release contient un premier flux `updates` pour le démarrage initial ; il ne reçoit les versions suivantes que si la publication est configurée.

Les exécutables distribués par ce circuit ne sont pas présentés comme signés numériquement. Les empreintes SHA-256 ne remplacent pas une signature d'éditeur. Le partage doit être en lecture/exécution pour les collaborateurs et en écriture uniquement pour le compte de publication. Voir [les contrôles et prérequis de déploiement](UPDATE_AUTOMATIQUE.md).

## Sauvegarde et restauration

```bash
python backup.py --data-dir "C:\TechProcessData" --output "D:\Sauvegardes\tech-process-2026-10-30.zip"
```

L'utilitaire utilise l'API de sauvegarde SQLite puis copie les documents référencés par cet instantané. Il refuse d'écraser un fichier existant et s'interrompt en cas de document manquant. Ne pas copier seulement le fichier SQLite principal pendant une écriture en mode WAL. Le ZIP contient les données internes et empreintes des mots de passe : stockage protégé et chiffré selon les règles de l'entreprise.

Pour restaurer : arrêter le service, garder le dossier actuel intact, extraire la sauvegarde dans **un nouveau dossier vide** et relancer avec ce `--data-dir`. Ne pas extraire par-dessus une installation existante et ses WAL/SHM. Tester régulièrement la restauration. Les sessions sont invalidées au redémarrage.

## Contrôles présents et limites

- Autorisations côté serveur pour les lectures, changements et documents : administrateur global ; coordinateur gestionnaire de son espace ; membre lecteur de l'espace et éditeur du statut/avancement et des documents de ses propres tâches.
- PBKDF2-SHA256, sel aléatoire, 250 000 itérations ; jetons aléatoires en mémoire, durée maximale 12 heures ; limitation après huit échecs en cinq minutes par identifiant et IP.
- SQLite avec clés étrangères, WAL, attente de 10 secondes et transactions courtes. Contrôle de version des tâches contre les écrasements concurrents.
- Pièces jointes : noms de stockage aléatoires, taille 10 Mo, formats restreints ; pas d'antivirus intégré, utiliser celui de l'entreprise.
- Journal technique tournant de 1 Mo avec trois copies, sans mots de passe ni jetons. Historique métier conservé en base.
- Rappels exclusivement simulés, dédoublonnés en base ; intégration Microsoft Graph et autorisations de boîte mail non configurées.
- Requêtes client synchrones, délai maximal 12 secondes : une opération réseau lente peut momentanément immobiliser le pilote.
- Le lanceur peut conserver une version locale utilisable si le flux de mises à jour est indisponible. Cela ne constitue pas un mode hors connexion des données partagées : le service central reste nécessaire.
- Le flux automatique n'accepte que le schéma de données compatible (`data_schema: 1`). Pas de migration automatique entre schémas, de désactivation/récupération des comptes ni d'archivage. Sauvegarder avant toute évolution du schéma. Le service central n'est pas remplacé automatiquement par le lanceur.

## Vérifications

```bash
python -m unittest discover -s tests -v
# Linux sans écran :
QT_QPA_PLATFORM=offscreen python tests/gui_smoke.py
# Windows avec affichage :
python tests/gui_smoke.py
```

Les vérifications utilisent des données temporaires indépendantes des données de démonstration.

