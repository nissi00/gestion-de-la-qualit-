# Création et circuit documentaire

Dans Registre qualité, **Nouveau document** crée la fiche et le fichier Word ou Excel
dans le dossier partagé choisi. Le nom est calculé : `référence_nom_indice.docx` ou
`.xlsx`. **Emplacement GED / lien** ouvre le fichier. L’écriture utilise la session
Windows du poste client ; le service central ne lit pas les partages.

| Type | Trame | Format |
| --- | --- | --- |
| PO | Politique | Word |
| MA | Manuel, identique à Procédure selon la trame fournie | Word |
| PR | Procédure | Word |
| IT | Instruction de travail | Word |
| FOR | Formulaire / Registre | Word ou Excel |
| REG | Formulaire / Registre | Word ou Excel |
| FTE | Formulaire / Registre Excel | Excel |

Les modèles, logos et feuilles proviennent des trames fournies. Aucune feuille
vierge n’est ajoutée. Les exemples saisis dans le registre Excel sont retirés et
ses formules utilisent sa feuille Types, sans dépendre d’un classeur externe.

## Intervenants et dates

Les trois intervenants sont choisis parmi les comptes actifs et leur fonction est
obligatoire. Pour CON, SIMU et FAB, les trois comptes sont distincts.
Le document est créé sans échéance. La date d’effet reste séparée des échéances et
des dates de réalisation.

1. Le rédacteur enregistre et ferme le fichier, choisit **Rédaction terminée**,
   fixe l’échéance de vérification et transmet le document.
2. Le vérificateur choisit **Valider la vérification**, fixe l’échéance
   d’approbation et transmet le document, ou choisit **Demander des corrections**.
3. L’approbateur choisit **Approuver** ou **Demander des corrections**.

Une échéance dépassée n’empêche pas de valider l’étape.

Chaque validation renseigne sa date réelle, met à jour le cartouche du fichier et
enregistre l’intervenant dans l’historique. Une demande de corrections motivée
réactive la rédaction et efface les dates du nouveau passage ; les étapes
précédentes restent dans l’historique. Enregistrer dans Word ou Excel ne valide
pas automatiquement une étape.

**Envoyer un message aux destinataires**, décoché par défaut, active un mail au seul
intervenant de l’étape qui commence, avec le chemin du fichier et son échéance si elle est renseignée.
La case s’applique aux étapes suivantes. Les modes simulation, test et réel et
l’agent Outlook existant sont réutilisés. Aucune relance périodique documentaire
supplémentaire n’est ajoutée.

## Planning et tableau de bord

Un document créé depuis le registre apparaît dans **Mon activité → Mes documents à
traiter**, sans nouvelle tâche dans le Gantt. Seules les étapes actives sont proposées.

Dans le planning, **Créer un document** ouvre le même formulaire et ajoute le document
au registre documentaire de l’espace ainsi qu’à la tâche. Deux rôles sont proposés :

- **Livrable attendu** : le rédacteur est le responsable de la tâche existante. Son
  action apparaît sur cette tâche, sans deuxième ligne d’activité documentaire.
  L’approbation termine la tâche lorsque tous ses livrables sont approuvés et que
  son préalable éventuel est terminé. Un livrable non approuvé empêche la clôture
  manuelle de la tâche.
- **Document support** : le document possède son circuit ; son approbation ne
  termine pas la tâche du planning.

**Associer un document** relie un document existant sans créer de fichier ni redémarrer
son circuit. Un document reste affecté à un seul espace et peut être relié à plusieurs
tâches de cet espace. Retirer le lien de sa tâche de production conserve le circuit
comme activité documentaire autonome. Pour réaffecter une tâche de production,
passer d’abord son document en support dans la fiche documentaire.

## Modifications, révisions et reprise

**Modifier le document** conserve le corps rédigé. Un changement de nom crée le fichier
au nouveau nom en conservant le précédent. Les changements de métadonnées de fond
ou d’intervenants réactivent la rédaction. **Nouvelle révision** crée une copie au
nouvel indice ; l’ancien fichier est conservé.

Le fichier doit être enregistré et fermé avant chaque validation. Pour Excel, un
changement de fichier après la rédaction ou la vérification demande une reprise
par corrections. Pour Word, les commentaires peuvent être enregistrés pendant la
vérification et l’approbation, selon le fonctionnement ci-dessous. Ces contrôles
ne constituent pas une surveillance permanente du partage ni une signature électronique.

### Commentaires dans Word

| Étape et intervenant connecté | Ouverture depuis le circuit, le planning ou Mon activité |
| --- | --- |
| Rédaction, rédacteur actif | Modification du contenu |
| Vérification, vérificateur actif | Commentaires uniquement ; texte, tableaux et images protégés |
| Approbation, approbateur actif | Commentaires uniquement ; texte, tableaux et images protégés |
| Autre intervenant ou document approuvé | Lecture seule |

Le vérificateur ou l’approbateur sélectionne le passage dans Word, puis utilise
**Révision → Nouveau commentaire**. Il enregistre et ferme Word avant de valider
l’étape ou de demander des corrections dans Tech Process. Les commentaires restent
dans le fichier lors des changements d’étape. Une demande de corrections retire
la protection de rédaction ; le rédacteur retrouve les remarques dans Word et
peut modifier le contenu avant une nouvelle vérification.

Une empreinte du contenu Word compare texte, structure, tableaux, images, styles
du document et liens. Les annotations, leurs ancrages et styles propres, les
statistiques Office et certains identifiants de sauvegarde ne changent pas cette
empreinte. Les éléments inconnus restent contrôlés : une différence non reconnue
entraîne un refus, plutôt qu'une validation permissive. Une modification du contenu
refuse l'étape, conserve le fichier et libère la tentative afin de permettre une
demande de corrections directement. Le SHA du fichier complet reste utilisé pour
éviter les écrasements lors d'une écriture ou d'une reprise interrompue.

Les anciens circuits Word sont activés à leur première ouverture par l’intervenant
actif en vérification/approbation, seulement si leur fichier correspond encore à
l’empreinte enregistrée. Cette activation garde l’étape, les dates et les mails
existants. Sinon, une demande de corrections permet de reprendre la rédaction.
Les fiches sans circuit ne sont pas converties automatiquement.

Cette évolution nécessite le client **et** le serveur compatibles (`word_comments`,
protocole `word-comments-v1`). Un ancien client est refusé sur un circuit ayant
activé ce mode. Avec un serveur antérieur, le nouveau client conserve l’ancien
fonctionnement et ne présente pas le mode commentaires. L'ouverture contrôlée
nécessite Windows et Microsoft Word installé ; en cas d'échec elle ne bascule pas
silencieusement vers une ouverture modifiable.

La protection Word limite les erreurs d'édition ; elle ne remplace pas les droits
du partage réseau. Elle n'est pas un mécanisme de confidentialité ni une signature.
Les tests automatisés couvrent les fichiers, le protocole, l'interface et le client
compilé. Le rendu réel du mode commentaires et l'ouverture COM restent à essayer
dans une session Windows équipée de Word avant déploiement général.

Une interruption laisse une opération reprenable : **Reprendre une opération** dans
le registre qualité, sous le même compte et de préférence sur le poste de départ.
Le journal local permet de confirmer une création déjà effectuée sans doublon ou
de rétablir le fichier précédent lors d’une annulation. Un fichier différent déjà
présent à destination n’est jamais écrasé à la création. Une opération suspendue
verrouille sa fiche jusqu’à sa reprise ou son annulation.

Si le fichier a changé pendant une tentative suspendue, la reprise propose de
conserver le fichier actuel et d’annuler seulement cette tentative. Les versions
de reprise sont conservées sur le poste et le circuit est débloqué ; aucune étape
n’est validée par cette annulation. Un document modifié après la rédaction ou la
vérification doit repasser par une demande de corrections avant de poursuivre.
Cette correction de reprise est côté client et utilise le protocole du serveur
0.2.50, sans migration supplémentaire.

## Données existantes

Les fiches antérieures conservent leurs fichiers, affectations et liens. Aucun
circuit ni mail rétroactif n’est créé. NTE devient REG : une référence REG disponible
est attribuée aux anciennes fiches NTE ; l’ancienne référence reste réservée et
consignée dans l’historique. Leurs fichiers physiques ne sont pas renommés.
Le lot ne réaffecte pas les documents sans espace.

### Commentaires dans Excel

Le classeur est protégé à la transmission. En vérification et en approbation,
l’intervenant actif l’ouvre dans Excel pour ajouter ses commentaires. Les
cellules, formules, objets et la structure restent protégés. Demander des
corrections redonne au rédacteur l’accès au contenu. Tech Process vérifie le
contenu du classeur avant de valider l’étape.

## Métadonnées documentaires

- Le statut « À réviser » est renommé « En validation », y compris dans les anciennes bases et les imports. Les étapes du circuit restent rédaction, vérification et approbation.
- La date d’effet est la date d’entrée dans le statut courant. Le circuit la renseigne à la création, à chaque transmission, au retour en rédaction et à l’approbation. Pour les fiches existantes, les dates manquantes sont reprises lorsqu’un événement correspondant est disponible. La prochaine revue part de la date d’entrée en vigueur, selon la périodicité de la fiche.
- Administration → Comptes possède un champ et une colonne Fonction. Les comptes existants gardent leurs identifiants et reçoivent initialement une fonction vide, à compléter par l’administrateur. Un nouveau document reprend les fonctions des comptes sélectionnés. Les fonctions déjà enregistrées avec un document restent conservées ; une nouvelle révision reprend les fonctions actuelles.
- Les échéances de vérification et d’approbation sont fixées à la transmission. Les échéances déjà enregistrées sont proposées dans le calendrier lorsqu’une étape est transmise.
- Les changements nécessitent la mise à jour du serveur et du client. Un client connecté à un ancien serveur garde les anciennes saisies jusqu’à cette mise à jour.
