# Conception de diagrammes dans Tech Process

## Utilisation

La base de ce lot est **v0.2.30**, dernière version dont le déploiement sur Tech_11 a été confirmé dans la conversation. Aucune fonction de planning, de registre qualité ou de rappel Outlook n'est retirée.

- Dans le menu de gauche, **Modélisation**, sous Administration, permet de choisir un projet/processus autorisé.
- Dans un projet/processus, l'onglet **Conception** ouvre la même liste.
- **Nouveau diagramme** : nom et modèle local facultatif (155 modèles livrés), puis dessin dans l'éditeur intégré. Les bibliothèques de formes, connecteurs et outils de dessin sont ceux de draw.io. L'icône de panneau en haut à gauche permet d'afficher/masquer la palette ; utiliser « Plus de formes » pour les bibliothèques.
- **Enregistrer** conserve le travail sur le serveur interne. Fermer et rouvrir le diagramme permet de poursuivre son édition. Les changements non enregistrés sont signalés à la fermeture.
- Les boutons Tech Process **Exporter .drawio / .png / .svg / .pdf** réalisent les exports localement. Utiliser ces boutons plutôt que les fonctions d'export en ligne présentes dans certains menus amont.
- `.drawio` conserve toutes les pages et reste modifiable. PNG, SVG et PDF exportent **la page active**, cadrée sur son dessin ; le PDF est vectoriel, de taille adaptée au dessin, pas une impression A4 multipage.
- Les membres, le coordinateur et les administrateurs ont accès aux diagrammes selon les droits actuels de l'espace. Un espace archivé reste consultable et exportable, en lecture seule. Les sous-espaces conservent leurs propres droits.

## Stockage, versions et confidentialité

Les diagrammes et leurs versions enregistrées sont dans les tables `model_diagrams` et `model_versions` du SQLite central :

`C:\Users\User\AppData\Local\TechProcess\serveur\tech_process.sqlite3`

Il n'y a pas de copie dans le dossier historique `documents`. Les sauvegardes SQLite existantes incluent ces tables. Chaque véritable enregistrement conserve une version et une entrée du journal. Ce lot n'ajoute pas d'écran de restauration des anciennes versions. Deux modifications concurrentes ne s'écrasent pas : le second enregistrement est refusé et l'utilisateur peut exporter son travail en `.drawio`.

L'éditeur web, ses formes, modèles, scripts et ressources sont **installés localement dans le paquet client**, distribué par le partage interne. Aucun hébergement public, abonnement, nom de domaine Internet, Docker ni serveur web supplémentaire n'est requis. Les ressources ne sont jamais chargées depuis GitHub pendant l'utilisation.

- Origine privée `techprocess-model://editor`, sans serveur HTTP supplémentaire.
- Profil Chromium éphémère séparé, sans cookies/cache persistants, stockage local désactivé ; ressources servies uniquement depuis le paquet.
- Cloud, IA, plugins et services distants désactivés. CSP et intercepteur refusent HTTP/HTTPS/WebSocket/file et les autres destinations externes, y compris les adresses LAN non autorisées. WebRTC, WebTransport, EventSource et sendBeacon sont désactivés ; téléchargements, nouvelles fenêtres et navigation externe sont bloqués.
- Le navigateur embarqué ne reçoit **aucun jeton d'authentification Tech Process**. Seul le code natif appelle l'API interne configurée avec les droits de l'utilisateur. Outlook et les communications natives existantes ne sont pas filtrés par ce profil.
- Les polices système déjà installées et les ressources locales sont utilisées. Des images externes ou une police distante ne sont pas téléchargées : incorporer les images dans le diagramme et choisir une police installée. Les exports SVG refusent les ressources qu'ils ne peuvent pas rendre autonomes.
- Internet peut être coupé pour l'éditeur ; le réseau interne reste nécessaire pour ouvrir/enregistrer les diagrammes et s'authentifier. Aucun mode d'enregistrement serveur hors réseau LAN n'est annoncé.

## Installation serveur sur Tech_11

Le circuit automatique existant continue de distribuer **le client**. Il ne remplace pas le service serveur. Télécharger le paquet `TechProcess-Serveur-VERSION.zip` de cette release et extraire **tout** son contenu ; ne pas copier uniquement l'EXE. Exécuter les étapes ci-dessous dans **Windows PowerShell en administrateur, sous le compte User de Tech_11**. Remplacer `VERSION` par la version de la release, à chaque endroit indiqué.

1. Vérifier le nouveau programme :

```powershell
$tpSource = "$env:USERPROFILE\Downloads\TechProcess-Serveur-VERSION"
& "$tpSource\TechProcessServeur.exe" --version
```

2. Fermer les clients Tech Process, arrêter les deux tâches. Ces commandes ne modifient pas leur configuration ni le mode réel des mails :

```powershell
$ErrorActionPreference = 'Stop'
$tpNames = 'TechProcess-Serveur','TechProcess-Outlook'
$tpNames | ForEach-Object { Disable-ScheduledTask -TaskName $_ | Out-Null; Stop-ScheduledTask -TaskName $_ }
Start-Sleep -Seconds 5
$tpOld = 'C:\Users\User\TechProcessServeur'
$tpRunning = Get-CimInstance Win32_Process | Where-Object {
    $_.ExecutablePath -and $_.ExecutablePath.StartsWith($tpOld + '\',[StringComparison]::OrdinalIgnoreCase)
}
$tpRunning | Select-Object Name,ProcessId,ExecutablePath
```

La liste doit être vide avant de continuer. Si un processus reste, ne pas remplacer les fichiers en cours d'utilisation ; conserver la sortie pour diagnostic. Ne pas arrêter les autres processus Outlook ou Python de Windows.

3. Sauvegarder **toutes les données**, service arrêté, puis remplacer le dossier programme en conservant l'ancien. Les données restent en dehors de celui-ci :

```powershell
$tpData = 'C:\Users\User\AppData\Local\TechProcess\serveur'
$tpStamp = Get-Date -Format 'yyyyMMdd-HHmmss'
$tpBackup = "C:\Users\User\AppData\Local\TechProcess\sauvegardes\avant-conception-$tpStamp"
New-Item -ItemType Directory -Path $tpBackup | Out-Null
Copy-Item -LiteralPath $tpData -Destination "$tpBackup\serveur" -Recurse
if (-not (Test-Path "$tpBackup\serveur\tech_process.sqlite3")) { throw 'Sauvegarde absente.' }
if (Get-CimInstance Win32_Process | Where-Object { $_.ExecutablePath -and $_.ExecutablePath.StartsWith($tpOld + '\',[StringComparison]::OrdinalIgnoreCase) }) { throw 'Un programme serveur tourne encore.' }
$tpPrevious = "C:\Users\User\TechProcessServeur-ancien-$tpStamp"
Move-Item -LiteralPath $tpOld -Destination $tpPrevious
Copy-Item -LiteralPath $tpSource -Destination $tpOld -Recurse
& "$tpOld\TechProcessServeur.exe" --version
```

4. Redémarrer et vérifier le serveur **avant de relancer l'agent mail** :

```powershell
Enable-ScheduledTask -TaskName 'TechProcess-Serveur' | Out-Null
Start-ScheduledTask -TaskName 'TechProcess-Serveur'
Start-Sleep -Seconds 5
py -c "import ssl,urllib.request,json; c=ssl.create_default_context(cafile=r'C:\Users\User\AppData\Local\TechProcess\certificats\autorite.crt'); o=urllib.request.build_opener(urllib.request.ProxyHandler({}),urllib.request.HTTPSHandler(context=c)); r=json.load(o.open('https://127.0.0.1:8765/health',timeout=20)); print(json.dumps(r)); assert r.get('ok') and 'modeling' in r.get('features',[]) and r.get('mail_mode')=='live' and r.get('mail_provider')=='outlook'"
if ($LASTEXITCODE -ne 0) { throw 'Vérification échouée : conserver Outlook arrêté et examiner le journal serveur.' }
Enable-ScheduledTask -TaskName 'TechProcess-Outlook' | Out-Null
Start-ScheduledTask -TaskName 'TechProcess-Outlook'
Get-ScheduledTask -TaskName 'TechProcess-Serveur','TechProcess-Outlook' | Format-Table TaskName,State
```

Aucun nettoyage documentaire, nouvelle saisie de comptes, changement de certificat ou reconfiguration des mails n'est nécessaire pour ce lot. Le serveur ajoute seulement les tables de diagrammes. Le paquet client compatible avec un ancien serveur affiche une invitation à mettre à jour celui-ci, sans ouvrir un registre de diagrammes alternatif.

5. Laisser **TechProcess-Publication** récupérer la release (prochaine vérification, au plus tard 15 minutes tant que le compte reste connecté), puis fermer/rouvrir Tech Process via **TechProcessDemarrer.exe** / Toolhub. Contrôler le numéro affiché. Prévoir un premier téléchargement plus volumineux car Qt WebEngine et les ressources draw.io sont inclus ; aucun Python n'est à installer chez les collaborateurs.

En cas d'erreur de copie/redémarrage : conserver les deux tâches arrêtées, remettre le dossier programme `$tpPrevious` à son emplacement stable après avoir écarté le nouveau dossier. Ne jamais écraser le dossier de données avec une ancienne sauvegarde après que des utilisateurs ont repris le travail sans examiner les changements intervenus. Les tables ajoutées par ce lot n'empêchent pas le programme v0.2.30 d'utiliser ses données habituelles.

## Vérifications et limites

Contrôles réalisés dans l'environnement de développement : création réelle de formes/connecteurs dans draw.io, enregistrement via API, réouverture, export `.drawio`/PNG/SVG/PDF, rendu visuel PNG/PDF, bibliothèques locales, espace archivé en lecture seule, droits par espace, conflit de versions, sauvegarde/restauration SQLite et navigation de l'application.

Contrôle réseau réel : journal des requêtes du profil, journal réseau Chromium pendant les opérations, tentatives HTTP/HTTPS volontairement interdites, serveur TCP témoin recevant **zéro connexion**, API native toujours opérationnelle. Aucun événement de connexion TCP/UDP ni résolution de nom de destination externe n'a été observé dans le journal Chromium de cette séquence. Le traçage système par ptrace n'est pas disponible dans cet environnement ; cela n'est pas présenté comme une capture exhaustive des paquets de tous les postes.

Le workflow Windows exécute les tests, construit le paquet, puis exerce l'éditeur **dans l'exécutable compilé** avec données fictives temporaires : sauvegarde, réouverture, exports et sonde réseau. La publication est bloquée en cas d'échec. Les tests locaux Linux ont nécessité les options hors écran et `--no-sandbox` propres au conteneur de test ; **ces options ne sont pas ajoutées à la configuration de production**.

À vérifier sur vos postes Windows après installation : affichage et polices avec vos écrans, autorisation ESET de l'exécutable et de son sous-processus QtWebEngineProcess sans désactiver l'antivirus, accès avec deux comptes réels, sauvegarde du SQLite, ouverture/export avec Internet coupé et LAN actif, contrôle ESET ou capture réseau du composant sur votre réseau. L'intégration ne modifie pas vos règles générales de pare-feu.

Limites de ce lot : XML 4 Mo maximum, contenu décompressé 16 Mo, 100 pages par fichier ; exports d'image limités à 64 millions de pixels et PDF à 18 000 pixels par côté ; pas de coédition en temps réel, suppression de diagramme ni restauration de version via l'interface ; sauvegarde explicite avec avertissement à la fermeture ; pas d'IA, cloud, ressources Web distantes, importateurs nécessitant un service externe ni garantie sur tous les cas avancés de draw.io. Les versions conservées augmentent progressivement la taille du SQLite. PNG/SVG/PDF portent sur la page active.

Les mentions et licences sont dans `THIRD_PARTY_NOTICES.md`, `third_party` et le bouton **Licences**. Le code source et le script de construction restent disponibles dans le dépôt privé de l'entreprise.
