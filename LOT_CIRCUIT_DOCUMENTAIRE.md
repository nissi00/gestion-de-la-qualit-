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

Les trois intervenants sont choisis parmi les comptes actifs. Leur fonction et les
trois échéances sont obligatoires ; les échéances suivent l’ordre rédaction,
vérification, approbation. Pour CON, SIMU et FAB, les trois comptes sont distincts.
La date d’effet reste séparée des échéances et des dates de réalisation.

1. Le rédacteur enregistre et ferme le fichier puis choisit **Rédaction terminée**.
2. Le vérificateur choisit **Valider la vérification** ou **Demander des corrections**.
3. L’approbateur choisit **Approuver** ou **Demander des corrections**.

Chaque validation renseigne sa date réelle, met à jour le cartouche du fichier et
enregistre l’intervenant dans l’historique. Une demande de corrections motivée
réactive la rédaction et efface les dates du nouveau passage ; les étapes
précédentes restent dans l’historique. Enregistrer dans Word ou Excel ne valide
pas automatiquement une étape.

**Envoyer un message aux destinataires**, décoché par défaut, active un mail au seul
intervenant de l’étape qui commence, avec son échéance et le chemin du fichier.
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

Le fichier doit être enregistré et fermé avant chaque validation. Si son empreinte
change après la rédaction ou la vérification, l’étape suivante demande une reprise
par corrections. Ce contrôle détecte un changement de fichier ; il ne constitue
pas une surveillance permanente du partage ni une signature électronique.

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
