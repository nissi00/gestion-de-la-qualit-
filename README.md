# Tech Process — gestion de la qualité

Application de bureau interne de gestion de projets et de processus qualité pour **Tech Systèmes**, développée avec Python, PySide6 et SQLite.

**Version pilote : 0.1.0. Les rappels sont simulés : aucun mail Outlook n'est envoyé.**

## Fonctionnalités

- Accueil par cartes, recherche et filtres, projets, processus qualité et sous-processus.
- Coordinateur et collaborateurs autorisés par espace ; connexion à l'ouverture des détails.
- Session conservée jusqu'à la fermeture complète de l'application ou la déconnexion, avec une limite technique de 12 heures.
- Planning Gantt natif avec tâches, responsables, dates, statuts, avancement et dépendances fin-début.
- Documents par tâche, indicateurs de pièces attendues, commentaires et historique des actions.
- Tableau de bord personnel, administration et simulation des rappels dédoublonnés.
- Service central interne et utilitaire de sauvegarde SQLite avec documents.

## Démarrer sur Windows

Installer Python 3.11+ 64 bits (Python 3.12 conseillé), extraire les sources puis lancer **`LANCER_DEMO_WINDOWS.bat`**. Le premier lancement installe les dépendances et nécessite Internet.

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

Les clients de bureau communiquent avec un service central interne. SQLite et les documents restent sur le disque de cette machine ; les clients ne doivent pas ouvrir directement une base placée dans un partage réseau.

Voir [GUIDE_TECHNIQUE.md](GUIDE_TECHNIQUE.md) pour HTTPS, l'initialisation du premier compte, les clients, les sauvegardes et la restauration. Le déploiement sur TECH26 et l'intégration dans Toolhub restent à configurer avec l'informatique. Ce dépôt n'effectue aucun déploiement automatique.

## Tests

```bash
python -m unittest discover -s tests -v
# Linux sans écran :
QT_QPA_PLATFORM=offscreen python tests/gui_smoke.py
```

Les 15 tests métier/transport couvrent les droits, sessions, documents, dépendances, versions concurrentes, rappels, persistance et restauration. Les tests emploient des données temporaires. Les captures Qt jointes sont fictives.

## Documentation et limites

- [Notice utilisateur](LIRE_MOI.txt)
- [Guide technique](GUIDE_TECHNIQUE.md)
- [Validation](VALIDATION.txt)
- [Aperçus de l'interface](apercus/)

La version actuelle ne comprend pas l'envoi réel de mails, la connexion Microsoft, les mises à jour et migrations automatiques, le glisser-déposer des tâches, ni le workflow de versions et d'approbation des procédures. Les dépendances ne recalculent pas automatiquement les dates. Sauvegarder la base et les documents avant toute mise à jour.
