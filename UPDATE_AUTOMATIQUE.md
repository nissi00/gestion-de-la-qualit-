# Tech Process — mises à jour automatiques

La série **0.2.x** ajoute un lanceur stable et une publication centralisée des versions Windows. Après la configuration initiale, les collaborateurs ouvrent Tech Process depuis Toolhub ; ils ne téléchargent plus les sources et ne reconstruisent plus les exécutables.

Le code fournit le mécanisme. Son activation dans l'entreprise nécessite encore le chemin réel du partage, les droits de publication, une machine Windows autorisée et la configuration de Toolhub. Le service central sur TECH26 reste à installer séparément.

Le dossier partagé indiqué pour ce projet est **`M:\Informatique`**. Prévoir un sous-dossier dédié **`M:\Informatique\TechProcess`**, et le flux dans **`M:\Informatique\TechProcess\updates`**. Ces dossiers n'ont pas été créés à distance. Pour une tâche exécutée sous un autre compte ou sans session ouverte, l'informatique doit fournir le chemin réseau UNC correspondant ; la lettre `M:` peut ne pas être disponible dans ce contexte.

## Ce qui se passe à chaque version

1. Une modification est intégrée à `main` dans le dépôt GitHub privé.
2. GitHub Actions exécute les tests, construit les exécutables Windows et vérifie le paquet avant publication. La version suit le numéro de construction, sous la forme `0.2.<numéro>`.
3. La machine de publication récupère la dernière release stable et vérifie son paquet. Elle copie d'abord le paquet complet dans le dossier interne, puis actualise `channel.json`.
4. Au prochain lancement, `TechProcessDemarrer.exe` compare la version disponible avec la copie locale de l'utilisateur. Il télécharge ou copie la nouvelle version, la contrôle, puis ouvre l'application.

La tâche de publication proposée vérifie GitHub toutes les 15 minutes. La nouvelle version atteint ensuite chaque utilisateur à son prochain lancement. Une fenêtre déjà ouverte n'est pas fermée pour imposer une mise à jour.

## Une seule transition depuis la version 0.1

L'ancien `TechProcess.exe` 0.1 ne contient aucun mécanisme de mise à jour. Il faut donc **une seule fois** récupérer un paquet d'installation Windows validé de la nouvelle série, l'extraire entièrement et utiliser **`TechProcessDemarrer.exe`** à la place de l'ancien raccourci.

Le paquet d'installation contient le lanceur, `techprocess-launcher.json`, un dossier `updates` avec la première version prête à installer et les outils d'administration. Le premier lancement peut ainsi être essayé depuis le dossier extrait. **Ce flux local de premier essai ne se renouvelle pas tout seul** : pour les versions suivantes, il faut le relier à la publication GitHub privée ou au partage d'entreprise alimenté par celle-ci.

Pour les collaborateurs, l'informatique peut effectuer cette transition en changeant une seule cible dans Toolhub. Ils n'ont besoin ni de Python ni d'un compte GitHub.

## Organisation du dossier partagé

Exemple d'organisation à adapter au partage réel de l'entreprise :

```text
TechProcess/
  TechProcessDemarrer.exe
  techprocess-launcher.json
  updates/
    channel.json
    TechProcess-client-0.2.1.zip
    TechProcess-client-0.2.2.zip
```

Les collaborateurs ont des droits **lecture et exécution** sur ce dossier. Seuls les comptes autorisés à publier ont le droit d'écriture. Les outils de publication peuvent rester dans un dossier d'administration distinct.

Le programme de publication fait heriter au paquet les droits du dossier `updates`,
y compris apres son renommage atomique. Si un paquet publie avec la version 0.2.6
est lisible par son proprietaire mais pas par les collaborateurs, retablir les
droits herites pour ce seul fichier avec `icacls "CHEMIN_DU_PAQUET.zip" /reset`,
sous le compte de publication. Verifier que les droits du dossier parent accordent
la lecture aux collaborateurs et reservent l'ecriture aux responsables de publication.
Le lanceur ne remplace pas automatiquement l'outil d'administration de publication :
pour cette correction, remplacer une fois `TechProcessPublication.exe` par la version
corrigee, au meme emplacement que celui utilise par la tache planifiee.
La release fournit aussi `TechProcessPublication.exe` separement pour effectuer
ce remplacement sans recuperer l'ensemble du paquet d'installation.

Le lanceur décompresse les programmes sous `%LOCALAPPDATA%\TechProcess\versions`. Cette copie est réalisée automatiquement et évite de remplacer un exécutable partagé encore ouvert par un autre utilisateur. Les utilisateurs continuent simplement à cliquer sur Toolhub.

La base de démonstration demeure sous `%LOCALAPPDATA%\TechProcess\demonstration`. La base et les documents du service central restent à leur emplacement serveur. Le lanceur ne les déplace pas et ne les remplace pas.

## Configurer le lanceur dans Toolhub

Placer `techprocess-launcher.json` à côté de `TechProcessDemarrer.exe`. Exemple pour un essai en démonstration :

```json
{
  "feed": "updates",
  "locked": true
}
```

`feed` désigne le dossier contenant `channel.json` et les paquets. Un chemin relatif est résolu par rapport au dossier du lanceur, même si Toolhub utilise un autre dossier de travail. Une adresse de dossier HTTPS est également possible ; HTTP n'est pas accepté pour ce flux.

Pour utiliser les données partagées, ajouter `server` avec l'adresse HTTPS réelle du service central et, si nécessaire, `ca_file` avec le chemin de l'autorité de certification interne. Ces paramètres ne doivent être ajoutés qu'une fois le service configuré. Sans `server`, le programme reste en démonstration locale.

Avec `locked: true`, le fichier commun est géré par l'informatique et les préférences utilisateur ne le remplacent pas. Sinon, `TechProcessDemarrer.exe --configure` permet de choisir une source et conserve cette préférence dans `%LOCALAPPDATA%\TechProcess\launcher\config.json`.

La cible Toolhub est **`TechProcessDemarrer.exe`**, et non une version particulière de `TechProcess.exe`. L'administrateur doit confirmer que Toolhub accepte ce chemin et les droits d'exécution associés.

## Configurer la publication depuis GitHub privé

Cette opération est faite une seule fois par le responsable de publication, après la première release Windows réussie.

1. Choisir une machine Windows autorisée à accéder à GitHub et à écrire dans le dossier `updates` du partage.
2. Préparer un jeton GitHub finement limité au dépôt `nissi00/gestion-de-la-qualit-`, avec **Contents: Read-only**. Il sert à récupérer les releases privées. Ne pas coller ce jeton dans la conversation, un fichier JSON ou le dépôt.
3. Sous le compte Windows qui effectuera les publications, lancer :

   ```powershell
   .\TechProcessPublication.exe --configure
   ```

   Indiquer le dépôt et le dossier réel des mises à jour. Le jeton est demandé en saisie masquée, vérifié, puis conservé dans le **Gestionnaire d'informations d'identification Windows** de ce compte. Le fichier `publisher.json` contient le dépôt et le chemin, pas le jeton.

4. Vérifier qu'une version est prête dans le partage et que `channel.json` y est présent.
5. Pour installer la vérification périodique sous ce compte :

   ```powershell
   .\TechProcessPublication.exe --install-task
   ```

   La tâche `TechProcess-Publication` s'exécute à la connexion et toutes les 15 minutes, **pendant que la machine est allumée et que ce compte est connecté**. Si Windows refuse la création, demander sa configuration à l'informatique.

Cette tâche utilisateur peut servir au pilote. Pour une publication permanente même sans session ouverte, l'informatique doit configurer une tâche ou un service avec une identité dédiée sur TECH26 ou une autre machine adaptée, et y initialiser l'accès GitHub sous cette même identité. L'accès au dossier partagé seul ne permet pas de configurer TECH26.

Le jeton reste sur la machine de publication. Aucun identifiant GitHub n'est incorporé au lanceur ni demandé aux collaborateurs. Prévoir son renouvellement avant expiration.

## Contrôles et reprise après incident

- L'installation utilise un dossier temporaire. Le paquet et l'exécutable sont vérifiés par SHA-256, puis le nouveau programme effectue un contrôle de démarrage avant activation.
- Une archive incomplète, un chemin dangereux, une version déjà publiée modifiée ou une incompatibilité de format sont refusés.
- Si la mise à jour échoue ou si la source est indisponible, une version locale déjà vérifiée peut continuer à être utilisée. Une première installation exige une source accessible et valide.
- Le lanceur conserve une version précédente. `TechProcessDemarrer.exe --previous` permet de l'ouvrir une fois lorsqu'elle est disponible. Un échec immédiat de démarrage peut également déclencher un retour à la précédente.
- Les journaux du lanceur se trouvent sous `%LOCALAPPDATA%\TechProcess\launcher` ; ceux de publication sous `%LOCALAPPDATA%\TechProcess\publication`.

**Les SHA-256 contrôlent l'intégrité, pas l'identité de l'éditeur.** La confiance repose sur HTTPS et/ou sur les autorisations du partage interne. Le flux n'est pas annoncé comme un mécanisme de signature numérique des releases. Toute personne qui peut modifier le flux peut fournir du code exécuté par les postes : l'écriture doit rester réservée aux responsables de publication.

## Ce qui reste distinct des mises à jour des postes

Le déploiement automatique concerne le **client** compatible avec `data_schema: 1`. Une release demandant un autre schéma est bloquée : elle nécessite une migration planifiée et une sauvegarde. Il ne suffit pas de changer ce numéro pour rendre une migration sûre.

Le service central n'est pas remplacé automatiquement par le lanceur. Ses mises à jour, son redémarrage, les migrations et la sauvegarde des documents restent des opérations d'administration à organiser. Le paquet serveur d'une release permet d'en préparer la mise à jour, avec validation de compatibilité avant diffusion aux postes.

La construction GitHub, les permissions GitHub Actions, le flux interne et le lancement réel depuis Toolhub doivent être vérifiés avant de déclarer le processus actif dans l'entreprise. L'envoi Outlook reste simulé tant que l'intégration Microsoft 365 n'est pas configurée.

### Stockage des constructions GitHub

Les propositions de modification exécutent les tests Windows, la construction et le contrôle des exécutables, sans conserver de paquets temporaires dans GitHub Actions. Après fusion sur main, un job Windows reconstruit, vérifie puis publie directement les fichiers dans la release GitHub, d’abord en brouillon. La publication reste conditionnée aux contrôles réussis. Ce circuit évite le quota de stockage des artifacts Actions ; les exécutables distribués restent dans les releases.
