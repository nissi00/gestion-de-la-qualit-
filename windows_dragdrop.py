"""Lecture des pièces jointes transmises par les formats de fichiers du shell Windows."""

from __future__ import annotations

import os
import re
import struct


MIME_PREFIX = 'application/x-qt-windows-mime;value='
_DESCRIPTOR_NAMES = ('FileGroupDescriptorW', 'FileGroupDescriptor')
_FILE_CONTENTS = f'{MIME_PREFIX}"FileContents"'
# FILEDESCRIPTOR : indicateurs, CLSID et géométrie, attributs, dates, taille et nom.
# Les tailles fixées par Windows valent aussi quand les tests tournent sous Linux.
_DESCRIPTOR_FIELDS = struct.Struct('<I32xI24xII')
_DESCRIPTOR_COUNT = struct.Struct('<I')
_FD_ATTRIBUTES = 0x04
_FD_FILE_SIZE = 0x40
_FILE_ATTRIBUTE_DIRECTORY = 0x10


def has_virtual_files(mime_data) -> bool:
    """Vérifie les formats annoncés sans lire les pièces jointes."""
    supported = {f'{MIME_PREFIX}"{name}"'.casefold() for name in _DESCRIPTOR_NAMES}
    return any(fmt.casefold() in supported for fmt in mime_data.formats())


def _descriptor_names(raw: bytes, wide: bool) -> list[tuple[str, bool, int | None]]:
    header_size = _DESCRIPTOR_COUNT.size
    name_size = 520 if wide else 260
    descriptor_size = _DESCRIPTOR_FIELDS.size + name_size
    if len(raw) < header_size:
        raise ValueError('Le descripteur de fichiers Windows est incomplet.')
    count, = _DESCRIPTOR_COUNT.unpack_from(raw)
    if not 1 <= count <= 100 or len(raw) < header_size + count * descriptor_size:
        raise ValueError('La liste de fichiers transmise par l’application source est invalide.')
    result = []
    encoding = 'utf-16-le' if wide else 'mbcs' if os.name == 'nt' else 'cp1252'
    for index in range(count):
        offset = header_size + index * descriptor_size
        flags, attributes, size_high, size_low = _DESCRIPTOR_FIELDS.unpack_from(raw, offset)
        start = offset + _DESCRIPTOR_FIELDS.size
        name = raw[start:start + name_size].decode(encoding, errors='replace').split('\0', 1)[0]
        size = (size_high << 32) | size_low if flags & _FD_FILE_SIZE else None
        is_directory = bool(flags & _FD_ATTRIBUTES and attributes & _FILE_ATTRIBUTE_DIRECTORY)
        result.append((name, is_directory, size))
    return result


def extract_virtual_files(mime_data) -> list[tuple[str, bytes]]:
    """Extrait les fichiers du descripteur et les contenus Qt indexés."""
    formats = {fmt.casefold(): fmt for fmt in mime_data.formats()}
    for name in _DESCRIPTOR_NAMES:
        descriptor_format = formats.get(f'{MIME_PREFIX}"{name}"'.casefold())
        if descriptor_format:
            names = _descriptor_names(bytes(mime_data.data(descriptor_format)), name.endswith('W'))
            break
    else:
        return []

    unindexed = formats.get(_FILE_CONTENTS.casefold())
    indexed = {}
    for fmt in formats.values():
        match = re.fullmatch(re.escape(_FILE_CONTENTS) + r';\s*index\s*=\s*(\d+)', fmt, re.IGNORECASE)
        if match:
            indexed[int(match[1])] = fmt

    extracted = []
    for index, (name, is_directory, expected_size) in enumerate(names):
        if is_directory:
            continue
        # Qt permet d'ajouter l'index lors de la lecture même si formats()
        # annonce seulement FileContents. L'index 0 sert aussi au dépôt unique.
        candidates = [indexed.get(index, f'{_FILE_CONTENTS};index={index}')]
        if len(names) == 1 and unindexed:
            candidates.append(unindexed)
        for fmt in candidates:
            content = bytes(mime_data.data(fmt))
            if content and (expected_size is None or len(content) == expected_size):
                extracted.append((name, content))
                break
        else:
            raise ValueError(f'Le contenu de « {name} » est absent ou incomplet dans le dépôt.')
    return extracted
