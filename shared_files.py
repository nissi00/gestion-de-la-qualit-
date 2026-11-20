"""Chemins de documents partagés ; aucun accès réseau depuis le serveur."""
from __future__ import annotations

import ntpath
import os
import re

from core import Error

EXTENSIONS = {'.pdf', '.png', '.jpg', '.jpeg', '.gif', '.webp', '.txt', '.csv',
              '.doc', '.docx', '.xls', '.xlsx', '.ppt', '.pptx', '.odt', '.ods', '.rtf'}


def shared_path(value):
    """Valide un fichier UNC déclaré, sans lire le fichier ni vérifier son existence."""
    if not isinstance(value, str) or len(value) > 2000 or any(ord(ch) < 32 for ch in value):
        raise Error('Le chemin du document partagé est invalide.')
    value = value.strip().replace('/', '\\')
    parts = value[2:].split('\\') if value.startswith('\\\\') else []
    if (len(parts) < 3 or any(not p or p in ('.', '..') or p.endswith((' ', '.')) for p in parts)
            or any(ch in value[2:] for ch in ':*?"<>|')
            or parts[0] in ('.', '?') or ntpath.splitext(value)[1].lower() not in EXTENSIONS):
        raise Error('Indiquez un fichier partagé au format \\\\serveur\\partage\\dossier\\document.docx. '
                    'Les chemins locaux, raccourcis et programmes ne sont pas acceptés.')
    return value


def portable_path(value):
    """Convertit un lecteur réseau Windows (M:, etc.) en chemin UNC sur le poste client."""
    value = value.strip()
    if re.match(r'^[A-Za-z]:[\\/]', value):
        if os.name != 'nt':
            raise Error('Utilisez le chemin réseau \\\\serveur\\partage plutôt qu’une lettre de lecteur.')
        import ctypes
        from ctypes import wintypes
        size = wintypes.DWORD(32768)
        remote = ctypes.create_unicode_buffer(size.value)
        api = ctypes.WinDLL('mpr', use_last_error=True).WNetGetConnectionW
        api.argtypes = [wintypes.LPCWSTR, wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD)]
        api.restype = wintypes.DWORD
        if api(value[:2], remote, ctypes.byref(size)) != 0:
            raise Error('Ce lecteur n’est pas un partage réseau accessible. Choisissez le fichier sur le serveur commun.')
        value = remote.value.rstrip('\\') + '\\' + value[3:].replace('/', '\\')
    return shared_path(value)


def shared_folder(value):
    """Valide un dossier UNC, sans le lire depuis le compte du serveur."""
    if not isinstance(value, str) or len(value) > 1800 or any(ord(ch) < 32 for ch in value):
        raise Error('Dossier partagé invalide.')
    value = value.strip().replace('/', '\\').rstrip('\\')
    parts = value[2:].split('\\') if value.startswith('\\\\') else []
    if (len(parts) < 2 or any(not p or p in ('.', '..', '?') or p.endswith((' ', '.')) for p in parts)
            or any(ch in value[2:] for ch in ':*?"<>|')):
        raise Error('Choisissez un dossier partagé au format \\\\serveur\\partage\\dossier.')
    return value


def portable_folder(value):
    if not isinstance(value,str) or not value.strip():raise Error('Choisissez le dossier partagé dans lequel créer le document.')
    # Reuse the Windows mapped-drive resolution, then remove the temporary leaf.
    return shared_folder(ntpath.dirname(portable_path(value.rstrip('\\/') + '\\__techprocess__.docx')))
