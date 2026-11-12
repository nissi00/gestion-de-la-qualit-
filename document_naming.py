"""Présentation documentaire ; le nom saisi et le fichier lié restent distincts."""
import re


DOCUMENT_REQUIRED = {
    'doc_type': 'Type', 'process_code': 'Processus', 'title': 'Nom',
    'indice': 'Indice', 'effect_date': 'Date d’effet', 'writer': 'Rédacteur',
    'verifier': 'Vérificateur', 'approver': 'Approbateur', 'status': 'Statut',
    'classification': 'Classification', 'location': 'Emplacement GED / lien',
}


def document_name(document):
    """Calcul à la lecture : aucune réécriture des noms ou références historiques."""
    name = re.sub(r'\s+', '_', str(document.get('title', '')).strip())
    return '_'.join(str(part).strip() for part in
                    (document.get('reference', ''), name, document.get('indice', ''))
                    if str(part).strip())
