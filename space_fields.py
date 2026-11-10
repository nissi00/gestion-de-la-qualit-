"""Attributs d'espace, validés aussi côté serveur et compatibles avec les anciennes fiches."""
from datetime import date

PROJECT_TYPES = ('Interne', 'Client')
PROCESS_FAMILIES = ('Management', 'Réalisation', 'Support')
SPACE_FIELDS = {'project_type', 'case_number', 'project_start', 'process_family'}
SPACE_KINDS = ('Projet', 'Processus qualité', 'Sous-processus')


def space_kind_label(kind):
    """Libellé public ; les anciennes valeurs stockées restent compatibles."""
    return 'Processus' if kind == 'Processus qualité' else kind


def validate_space_fields(data, kind):
    from core import Error
    if kind == 'Projet':
        nature = data.get('project_type', 'Interne')
        if nature not in PROJECT_TYPES:
            raise Error('Choisissez un projet interne ou client.')
        case, start = '', ''
        if nature == 'Client':
            case = data.get('case_number', '')
            start = data.get('project_start', '')
            if not isinstance(case, str) or not case.strip() or len(case) > 100:
                raise Error('Le numéro d’affaire est obligatoire pour un projet client (100 caractères maximum).')
            case = case.strip()
            try:
                if not isinstance(start, str) or date.fromisoformat(start).isoformat() != start:
                    raise ValueError
            except (ValueError, TypeError):
                raise Error('La date de début du projet client est obligatoire et doit être valide.')
        return dict(project_type=nature, case_number=case, project_start=start, process_family='')
    family = data.get('process_family', '')
    if family not in ('', *PROCESS_FAMILIES):
        raise Error('Choisissez la famille Management, Réalisation ou Support.')
    return dict(project_type='', case_number='', project_start='', process_family=family)


def space_caption(process):
    """Résumé de la fiche et du PDF. Les attributs clients restent protégés."""
    if process['kind'] == 'Projet':
        if process.get('project_type') == 'Client':
            start = process.get('project_start', '')
            return 'Projet client · Affaire ' + process.get('case_number', '') + (
                ' · Début du projet : ' + date.fromisoformat(start).strftime('%d/%m/%Y') if start else '')
        return 'Projet interne'
    return process.get('process_family', '')
