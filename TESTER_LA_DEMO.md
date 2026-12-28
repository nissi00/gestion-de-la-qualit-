# Tech Process · Démo Pilotage des affaires

Cette copie part de la version 0.2.92. Elle démarre son propre service local et utilise des données fictives dans `%LOCALAPPDATA%\TechProcess\demonstration-pilotage-affaires`. Les rappels sont en simulation.

## Lancer la démo sous Windows

1. Extraire entièrement le ZIP dans un nouveau dossier local.
2. Double-cliquer sur `LANCER_DEMO_WINDOWS.bat`. Ce lanceur prépare un environnement Python dans le dossier extrait et ouvre la démo. Le premier lancement demande Python 3.11 ou plus récent en 64 bits, ainsi qu’un accès Internet pour installer PySide6.
3. Vérifier le titre « Tech Process — Démo Pilotage des affaires ». Se connecter avec `admin` et le mot de passe `Demo-2026!`.

## Faire un premier essai

| À tester | Manipulation | Résultat attendu |
| --- | --- | --- |
| Créer les dossiers | Dans **Accueil des espaces**, cliquer sur **+ Créer un espace**. Choisir **Projet**, puis **Client**. Saisir par exemple « Affaire démo », le numéro `DEMO-001` et une date de début. Ouvrir **Registre documentaire → Dossiers du projet → Créer structure de dossiers** et valider le dossier de destination proposé. | La structure standard est créée sous `dossiers-projets`. **Ouvrir le dossier du projet** permet de vérifier dans l’Explorateur le dossier qui porte le numéro et le titre. |
| Classer un document | Sélectionner un dossier de l’arborescence, par exemple `05_ETUDES`. Glisser le fichier `Document_essai.txt` fourni dans le ZIP, ou utiliser **+ Ajouter un fichier**. Valider la fiche. | La copie et sa fiche apparaissent. Le fichier d’origine est toujours dans le dossier extrait. **Liens au registre qualité** donne accès aux liens qualité du projet. |
| Lier le document à une tâche | Dans **Planning et documents**, créer ou sélectionner une tâche, puis cliquer sur **Associer un document → Dossiers du projet**. Cocher le fichier déjà classé et enregistrer. Essayer **Ouvrir**, puis **Retirer le lien**. | Le fichier s’ouvre depuis son dossier actuel. Le lien disparaît de la tâche après le retrait et le fichier reste dans **Dossiers du projet**. |
| Enregistrer des coûts | Ouvrir **Portefeuille et coûts**. Dans le menu ⚙, ajouter un article et un sous-élément. Pour ce dernier, saisir 100 € de coût réel et 20 € de transport. Ajouter un montant client de 1 000 € et cliquer sur **Enregistrer**. Quitter puis rouvrir l’espace. | Le total réel avec transport est 120 € et la marge estimée 880 €. Les valeurs sont conservées. Si le montant client est vide, la marge est masquée. |
| Comparer les espaces | Ouvrir le projet interne **Préparation de l’audit**, puis le processus **Management de la qualité**. | Les deux ont un portefeuille propre. Leur onglet **Registre documentaire** garde la présentation existante. |
| Vérifier Outlook et Teams | Déposer une pièce jointe fictive dans **Dossiers du projet** depuis chaque application. | Si l’application fournit un fichier, sa fiche s’ouvre. Si elle fournit un lien, enregistrer d’abord le fichier puis le déposer depuis l’Explorateur. |

Le bouton **Associer un dossier existant** permet d’utiliser un sous-dossier déjà présent sous `dossiers-projets` pour un autre projet client de démo.

La génération suit l’onglet **Appli** du modèle validé, y compris les lignes à puces. Pour vérifier le modèle, crée un nouveau projet client puis ouvre son dossier dans l’Explorateur. Le nom prend la forme `DEMO-001_Affaire_démo`. Les espaces et les barres obliques deviennent des underscores. Vérifie par exemple `05_ETUDES\02_CAO\CAO_BE` et le raccourci sous `02_COMMANDE_CLIENT`, qui ouvre `00_GESTION_PROJET\04_Administratif_&_contrats`. Un projet déjà associé utilise les dossiers présents sur disque.
