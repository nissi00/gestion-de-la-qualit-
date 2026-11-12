# Tech Process — gestion de la qualité

Application de bureau interne de gestion de projets et de processus qualité pour **Tech Systèmes**, développée avec Python, PySide6 et SQLite.

**Série pilote : 0.2.x, avec lanceur de mises à jour automatiques. Les rappels restent simulés par défaut ; l'envoi Microsoft 365 nécessite une configuration du serveur et l'autorisation de l'informatique.**

## Fonctionnalités

- Accueil par cartes, recherche et filtres, projets, processus qualité et sous-processus.
- Coordinateur et collaborateurs autorisés par espace ; connexion à l'ouverture des détails.
- Session conservée jusqu'à la fermeture complète de l'application ou la déconnexion, avec une limite technique de 12 heures.
- Planning Gantt natif avec tâches, responsables, dates, statuts, avancement et dépendances fin-début.
- Export PDF client A4 paysage, tableau par mois/semaines, pagination, logo et repères facultatifs de vacances/livraison ; le Gantt interne conserve son affichage.
- Onglets Équipe et Sous-espaces séparés ; cartes des enfants directs sur une grille adaptative de cinq colonnes au maximum.
- Nom documentaire calculé à partir de la référence, du nom saisi et de l'indice ; formulaire documentaire obligatoire. Voir le [guide du lot](LOT_DOCUMENTS_PDF.md).
- Formulaire d’espace dynamique : projets internes ou clients (numéro d’affaire et date de début obligatoires), familles Management/Réalisation/Support pour processus et sous-processus.
- Registre documentaire qualité par espace : Liste Maître, révisions et historique, complétés par des [feuilles adaptables](REGISTRE_ADAPTABLE.md), un import Excel qui conserve le mappage du modèle et ajoute ses différences, les listes de choix et l’édition directe des cellules, sans dépôt des fichiers Word/PDF.
- Calendrier borné et vues Jour/Semaine/Mois, défilement avec noms et dates fixes, navigation Retour conservant la vue.
- Gestion des comptes, mots de passe provisoires et réinitialisation ; modification, archivage et suppression contrôlée des espaces et tâches.
- Documents du registre associés à plusieurs tâches, ouverture des originaux du partage commun, indicateurs de pièces attendues, commentaires et historique des actions.
- Tableau de bord personnel, administration et rappels dédoublonnés, en simulation ou par mail Microsoft 365 après configuration.
- Service central interne et utilitaire de sauvegarde SQLite avec documents.
- Construction Windows automatisée, publication des versions et lanceur qui installe une version vérifiée avant ouverture.

## Démarrer sur Windows

Pour les utilisateurs, récupérer **une fois** le paquet d'installation d'une release Windows validée, l'extraire et lancer **`TechProcessDemarrer.exe`**. Python n'est pas nécessaire sur leurs postes. Pour les versions suivantes, le lanceur utilise le flux interne configuré par l'informatique ; les collaborateurs ne téléchargent plus le projet et ne reconstruisent plus l'exécutable.

Le passage depuis l'ancien exécutable 0.1 nécessite cette transition unique. Le flux local inclus dans le paquet permet le premier essai ; il faut ensuite configurer son alimentation automatique depuis GitHub et le partage réel de l'entreprise. Voir [UPDATE_AUTOMATIQUE.md](UPDATE_AUTOMATIQUE.md).

Pour essayer ou développer depuis les sources, installer Python 3.11+ 64 bits (Python 3.12 conseillé) et lancer **`LANCER_DEMO_WINDOWS.bat`**. Le premier lancement installe les dépendances et nécessite Internet.

Compte fictif : **`admin` / `Demo-2026!`**. Comptes supplémentaires pour tester les droits : `alice`, `bruno`, `claire`, avec le même mot de passe de démonstration. Ne pas les utiliser pour une installation réelle.

Les données de démonstration restent sur le poste, sous `%LOCALAPPDATA%\TechProcess\demonstration` sur Windows.

## Lancer depuis les sources

```bash
python -m venv .venv
# Windows : .venv\Scripts\activate
# Linux/macOS : source .venv/bin/activate
python -m pip install -r requirements.txt
python app.py --demo
```

## Construire les exécutables Windows

Lancer **`CONSTRUIRE_EXE_WINDOWS.bat`** sur Windows :

- `dist\TechProcess\TechProcess.exe` : application utilisateur sans terminal.
- `dist\TechProcessServeur\TechProcessServeur.exe` : version console, à lancer avec `--serve` pour héberger le service central.

Conserver chaque dossier complet avec ses composants. Le dépôt versionne les sources, pas les exécutables, les bases ni les documents utilisateur.

## Installation partagée

Les clients de bureau communiquent avec un service central interne. SQLite et les éventuelles anciennes copies déposées restent sur le disque de cette machine. Les documents de travail liés restent sur le partage commun ; les clients ne doivent pas ouvrir directement une base placée dans un partage réseau.

Voir [GUIDE_TECHNIQUE.md](GUIDE_TECHNIQUE.md) pour HTTPS, l'initialisation du premier compte, les clients, les sauvegardes et la restauration, et [UPDATE_AUTOMATIQUE.md](UPDATE_AUTOMATIQUE.md) pour la distribution automatique des versions. Le partage réel, la machine de publication, le déploiement sur TECH26 et la cible Toolhub restent à configurer avec l'informatique. Le lanceur ne met pas à jour le service central ni son schéma de données.

Pour les rappels depuis la boîte professionnelle choisie, suivre [MAIL_MICROSOFT365.md](MAIL_MICROSOFT365.md) : autorisation Exchange limitée à l'expéditeur, configuration locale du serveur, essai sur une seule adresse puis activation. Aucun envoi réel n'est activé dans l'entreprise par la publication du code.

Alternative testée sur Tech_11 : [Outlook classique](MAIL_OUTLOOK.md), avec un agent dans la session Windows connectée et le compte Outlook existant. Le paquet serveur contient `TechProcessOutlook.exe`. Ce mode conserve la simulation par défaut et une phase de test vers une seule adresse.

## Tests

```bash
python -m unittest discover -s tests -v
# Linux sans écran :
QT_QPA_PLATFORM=offscreen python tests/gui_smoke.py
```

La suite métier/transport couvre les droits, sessions, documents, dépendances, versions concurrentes, rappels, persistance et restauration. Les tests de mise à jour vérifient aussi l'intégrité des paquets, l'activation et la conservation d'une version utilisable après un échec. Les tests emploient des données temporaires. Les captures Qt jointes sont fictives.

## Documentation et limites

- [Notice utilisateur](LIRE_MOI.txt)
- [Guide technique](GUIDE_TECHNIQUE.md)
- [Mises à jour automatiques](UPDATE_AUTOMATIQUE.md)
- [Rappels Microsoft 365](MAIL_MICROSOFT365.md)
- [Comptes, archives, calendrier et navigation](GESTION_ET_PLANNING.md)
- [Validation](VALIDATION.txt)
- [Aperçus de l'interface](apercus/)

La connexion des utilisateurs à l'application reste interne à Tech Process ; l'intégration Microsoft 365/Outlook concerne l'envoi des mails. Le glisser-déposer, les sous-tâches et le workflow de versions/approbation documentaire ne sont pas inclus. Les colonnes de gestion sont ajoutées au démarrage du nouveau serveur ; les mises à jour des clients restent limitées au protocole compatible. Le serveur central se remplace séparément après sauvegarde. Les dépendances ne recalculent pas automatiquement les dates. Voir le guide de gestion pour la migration et le retour arrière cohérent.



## Modélisation / Conception

Éditeur draw.io intégré et entièrement local, diagrammes multiples par espace, droits existants, enregistrements versionnés et exports `.drawio`, PNG, SVG et PDF. Voir [MODELISATION.md](MODELISATION.md) pour l’utilisation, l’installation serveur, les contrôles réseau et les limites, et [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) pour les licences. En développement, lancer `python scripts/prepare_drawio.py` après installation des dépendances. Le téléchargement de l’éditeur est réservé à la construction.

## Accueil des espaces

L'accueil présente Projets et Processus dans deux sections de quatre cartes par ligne. Il propose une recherche et des filtres par type et famille ; les sous-processus restent identifiés. Les archives sont accessibles dans Administration → Espaces. Voir [ACCUEIL_ESPACES.md](ACCUEIL_ESPACES.md) pour les règles de filtre et la compatibilité du serveur.
