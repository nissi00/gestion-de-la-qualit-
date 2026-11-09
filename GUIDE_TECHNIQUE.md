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

Les sources `app.py`, `core.py`, `transport.py`, `mailer.py`, `reminder_service.py`, `widgets.py`, `ui.py`, `calendar_view.py`, `quality.py`, `quality_excel.py`, `quality_ui.py`, `version.py` doivent rester ensemble. Le service seul utilise la bibliothèque standard et ne charge pas Qt. Le registre qualité ajoute des tables SQLite et nécessite donc une mise à jour du serveur avant utilisation ; voir [le guide du registre](REGISTRE_QUALITE.md).

## Architecture et réseau interne

Les modules `space_fields.py` et `space_ui.py` ajoutent la nature du projet, le numéro d’affaire, la date de début et la famille de processus. Les migrations SQLite ajoutent ces colonnes sans réécrire les tâches ni les documents. Les attributs clients sont exclus de la requête des cartes publiques. Les anciens projets sont internes et les familles ne sont pas imposées aux processus existants.

Le logo global est stocké dans la table `branding`, donc inclus dans la sauvegarde SQLite existante. `/branding` exige une session pour la lecture et le rôle administrateur pour l’écriture, avec numéro de version contre les remplacements concurrents. L’interface normalise PNG/JPEG en PNG RGB/RGBA 8 bits ; le serveur valide séparément signature, dimensions, CRC et taille décompressée, sans charger Qt. Les capacités `space_details` et `branding` sont annoncées par `/health`.

`planning_pdf.py` utilise QPdfWriter/QPainter déjà inclus dans PySide6, sans Office ni nouvelle bibliothèque. L’export est local, vectoriel, paginé et écrit via QSaveFile. Le client vérifie ses droits sur l’espace avant l’export, puis lit le logo. Les anciennes versions serveur restent utilisables : le formulaire masque les nouveaux champs et le PDF utilise le nom de l’entreprise. Une nouvelle version serveur est nécessaire pour enregistrer le logo et les attributs d’espace. Voir [le guide du planning](GESTION_ET_PLANNING.md).

Interface native PySide6 sur les postes ; API JSON Python sur une machine centrale ; SQLite sur le disque local de cette machine ; documents liés sur le serveur commun, ouverts directement par les postes. Les anciennes copies déposées peuvent être retirées après sauvegarde avec la commande de maintenance du guide du registre. Aucune page web, aucun hébergeur externe ni domaine public requis. Le démonstrateur lance le service sur `127.0.0.1`, sur un port libre. Le mode partagé lance un service distinct qui reste actif indépendamment des fenêtres des utilisateurs.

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

`--ca-file` est facultatif si la chaîne du certificat est déjà reconnue par le contexte TLS Python du poste. Aucune option ne désactive la validation des certificats. Aucun identifiant de session utilisateur ni jeton de connexion Tech Process n'est enregistré sur disque. Un raccourci peut contenir l'adresse et le chemin du certificat. Les nouveaux comptes et espaces se créent dans l'interface après connexion en administrateur.

## Exécutables Windows

Sur un poste Windows avec Python 64 bits, lancer **CONSTRUIRE_EXE_WINDOWS.bat**. Il construit deux dossiers avec PyInstaller :

- `dist\TechProcess\TechProcess.exe` : interface, démo par défaut ou `--server ...` dans un raccourci.
- `dist\TechProcessServeur\TechProcessServeur.exe` : console pour le service et l'initialisation.

Distribuer les dossiers complets et conserver les informations de licence Qt/PySide6 associées aux composants. Référence des licences : https://doc.qt.io/qtforpython-6/licenses.html . Les sources de l'application sont fournies pour l'utilisation et l'adaptation internes.

Le circuit automatique construit également `TechProcessDemarrer.exe` et l'outil d'administration `TechProcessPublication.exe`. La cible stable de Toolhub devient le lanceur. Il copie chaque version vérifiée dans `%LOCALAPPDATA%\TechProcess\versions`, en dehors des bases et documents. Le paquet d'installation d'une release contient un premier flux `updates` pour le démarrage initial ; il ne reçoit les versions suivantes que si la publication est configurée.

Les exécutables distribués par ce circuit ne sont pas présentés comme signés numériquement. Les empreintes SHA-256 ne remplacent pas une signature d'éditeur. Le partage doit être en lecture/exécution pour les collaborateurs et en écriture uniquement pour le compte de publication. Voir [les contrôles et prérequis de déploiement](UPDATE_AUTOMATIQUE.md).

## Rappels Microsoft 365

La simulation reste le mode par défaut, et la démonstration ne doit jamais envoyer de mail réel. Le service central peut être configuré pour envoyer les rappels depuis la boîte professionnelle personnelle choisie, sans Outlook ouvert sur un poste. L'autorisation Exchange `Application Mail.Send` doit être limitée à cette boîte par Application RBAC ; ne pas lui ajouter un consentement Entra plus large.

Sur le serveur Windows, avec le service arrêté :

```powershell
.\TechProcessServeur.exe --configure-mail --data-dir "C:\TechProcessData"
.\TechProcessServeur.exe --mail-status --data-dir "C:\TechProcessData"
.\TechProcessServeur.exe --test-mail --data-dir "C:\TechProcessData"
```

`--test-mail` exige la confirmation locale `ENVOYER` et réalise un envoi réel vers `test_recipient` en mode `test`, ou vers l'expéditeur en mode `live` ; la commande est refusée en simulation. Le secret d'application est saisi masqué, protégé par DPAPI machine et par des ACL locales, sous `mail-private/mail-secret-UUID.bin`. La configuration `mail-config.json` et le dossier `mail-private` restent exclusivement sur la machine du service. Ne pas les publier, les distribuer aux clients ou les inclure dans un ZIP de sauvegarde. Le serveur requiert une sortie HTTPS vers Microsoft 365 et doit rester actif pour les relances.

La procédure d'autorisation, les modes `simulation` / `test` / `live`, le contrôle de réception et le renouvellement du secret figurent dans [MAIL_MICROSOFT365.md](MAIL_MICROSOFT365.md). Aucun tenant ou expéditeur réel n'est activé par les tests du code.

## Mise à jour manuelle du serveur

Le mode Outlook classique est décrit dans [MAIL_OUTLOOK.md](MAIL_OUTLOOK.md). Il ajoute un agent de session Windows, distinct du serveur S4U, sans ouvrir SQLite depuis l’agent. Arrêter aussi la tâche `TechProcess-Outlook` avant tout remplacement du dossier serveur. Les confirmations de remise Outlook passent par des routes HTTPS exclusivement locales, avec clé dédiée protégée par Windows. `Remis à Outlook` ne signifie pas livré.

Les clients passent par le lanceur automatique. Le serveur se met à jour séparément : arrêter le service et sa tâche de relance, sauvegarder base et documents, extraire un paquet serveur complet dans un nouveau dossier, adapter la cible de démarrage et redémarrer avec le même `--data-dir`, l'identité et les certificats. Conserver l'ancien dossier pour retour arrière. L'exécutable et `_internal` doivent rester issus du même paquet. Ne pas écraser le dossier des données. Vérifier ensuite connexion client, mode mail et réception de test avant de réactiver les relances réelles. Les étapes figurent dans [le guide mail](MAIL_MICROSOFT365.md#mettre-à-jour-le-service-central).

## Sauvegarde et restauration

```bash
python backup.py --data-dir "C:\TechProcessData" --output "D:\Sauvegardes\tech-process-2026-10-30.zip"
```

L'utilitaire utilise l'API de sauvegarde SQLite puis copie les documents référencés par cet instantané. Il refuse d'écraser un fichier existant et s'interrompt en cas de document manquant. Ne pas copier seulement le fichier SQLite principal pendant une écriture en mode WAL. Le ZIP contient les données internes et empreintes des mots de passe : stockage protégé et chiffré selon les règles de l'entreprise.

Pour restaurer : arrêter le service, garder le dossier actuel intact, extraire la sauvegarde dans **un nouveau dossier vide** et relancer avec ce `--data-dir`. Ne pas extraire par-dessus une installation existante et ses WAL/SHM. Tester régulièrement la restauration. Les sessions sont invalidées au redémarrage. La sauvegarde n'inclut ni `mail-config.json` ni le dossier `mail-private` : reconfigurer le mail sur la machine cible après restauration, puis tester avant activation réelle.

## Contrôles présents et limites

- Autorisations côté serveur pour les lectures, changements et documents : administrateur global ; coordinateur gestionnaire de son espace ; membre lecteur de l'espace et éditeur du statut/avancement et des documents de ses propres tâches.
- PBKDF2-SHA256, sel aléatoire, 250 000 itérations ; jetons aléatoires en mémoire, durée maximale 12 heures ; limitation après huit échecs en cinq minutes par identifiant et IP.
- SQLite avec clés étrangères, WAL, attente de 10 secondes et transactions courtes. Contrôle de version des tâches contre les écrasements concurrents.
- Pièces jointes : noms de stockage aléatoires, taille 10 Mo, formats restreints ; pas d'antivirus intégré, utiliser celui de l'entreprise.
- Journal technique tournant de 1 Mo avec trois copies, sans mots de passe ni jetons. Historique métier conservé en base.
- Rappels dédoublonnés en base ; simulation par défaut, envoi Microsoft Graph possible après configuration et autorisation de la boîte. Une réponse Graph d'acceptation ne prouve pas la livraison au destinataire. Aucun accès Microsoft 365 réel n'est configuré par la construction du logiciel.
- Requêtes client synchrones, délai maximal 12 secondes : une opération réseau lente peut momentanément immobiliser le pilote.
- Le lanceur peut conserver une version locale utilisable si le flux de mises à jour est indisponible. Cela ne constitue pas un mode hors connexion des données partagées : le service central reste nécessaire.
- Le flux automatique conserve `data_schema: 1`. Les colonnes de gestion des comptes et archives sont ajoutées de façon additive au démarrage ; les clients détectent les fonctionnalités du serveur. Désactivation, réinitialisation, archivage et suppression contrôlée sont décrits dans [GESTION_ET_PLANNING.md](GESTION_ET_PLANNING.md). Sauvegarder avant mise à jour du serveur. Pour un retour arrière, restaurer le couple base/documents et binaires correspondant : un ancien serveur ignore les nouveaux états de sécurité. Le lanceur ne remplace pas le serveur central.

## Vérifications

```bash
python -m unittest discover -s tests -v
# Linux sans écran :
QT_QPA_PLATFORM=offscreen python tests/gui_smoke.py
# Windows avec affichage :
python tests/gui_smoke.py
```

Les vérifications utilisent des données temporaires indépendantes des données de démonstration.


## Documents liés au registre

`quality_task_links` stocke les associations tâche/fiche (plusieurs à plusieurs). Le service contrôle les espaces, les droits d’édition des tâches et les versions concurrentes. `quality_documents.verifier` et `quality_history.verifier` sont des colonnes additives avec valeur vide par défaut. La saisie de noms ne vaut pas validation. Les chemins partagés sont validés sans accès réseau du serveur. `shared_files.py` convertit les lecteurs réseau sur le client Windows et restreint l’ouverture à des fichiers documentaires UNC.

L’API `POST /tasks/{tid}/quality-documents` remplace les associations avec `document_ids` et la `version` de la tâche. `task_ids`, facultatif dans la modification d’une fiche, permet la même opération depuis le registre. Les changements incrémentent les versions des tâches concernées et, depuis le Gantt, celles des fiches concernées. `GET /processes/{pid}/quality/documents/{did}/location` exige une session autorisée avant de retourner le chemin actuel, jamais le contenu du fichier.

`document_maintenance.py` fournit un verrou local partagé avec le service et un nettoyage explicite avec sauvegarde préalable, audit et file persistante pour les suppressions physiques interrompues. Ne jamais utiliser la commande sur une base partagée ouverte par plusieurs serveurs. Arrêter les anciens services avant le premier nettoyage. Le marqueur `document_settings.links_only` interdit les nouveaux dépôts après la transition. Le schéma de distribution reste `data_schema: 1` (ajouts compatibles) ; un retour fonctionnel aux dépôts nécessite une restauration cohérente. Voir [la procédure complète](REGISTRE_QUALITE.md).
