"""Création d'une arborescence d'affaire et de ses raccourcis internes."""
from __future__ import annotations

import json
import os
import re
import tempfile
import unicodedata
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Iterator


VERSION = "1.0.0"
INVALID_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f\x7f]')
RESERVED_NAMES = re.compile(
    r"^(CON|PRN|AUX|NUL|CLOCK\$|CONIN\$|CONOUT\$|COM[1-9¹²³]|LPT[1-9¹²³])(?:\.|$)",
    re.IGNORECASE,
)
# Limite volontaire pour rester compatible avec les outils Windows usuels.
MAX_PATH_UNITS = 240
MAX_DIRECTORY_DEPTH = 3


class ValidationError(ValueError):
    """Saisie ou modèle incompatible avec la création d'un dossier Windows."""


class CreationError(RuntimeError):
    def __init__(self, message: str, retained: tuple[Path, ...] = ()):
        super().__init__(message)
        self.retained = retained


@dataclass(frozen=True)
class Folder:
    name: str
    children: tuple["Folder", ...] = ()


def _directory_paths(folders: tuple[Folder, ...], parent: Path) -> Iterator[Path]:
    for folder in folders:
        path = parent / folder.name
        yield path
        yield from _directory_paths(folder.children, path)


@dataclass(frozen=True)
class Shortcut:
    path: Path
    target: Path


@dataclass(frozen=True)
class Model:
    name: str
    version: str
    folders: tuple[Folder, ...]
    shortcuts: tuple[Shortcut, ...] = ()

    @property
    def subfolder_count(self) -> int:
        return self.total_count - 1 - len(self.folders)

    @property
    def total_count(self) -> int:
        return 1 + sum(1 for _ in _directory_paths(self.folders, Path(".")))


@dataclass(frozen=True)
class CreationPlan:
    destination: Path
    root: Path
    directories: tuple[Path, ...]
    shortcuts: tuple[Shortcut, ...] = ()


@dataclass(frozen=True)
class CreationResult:
    root: Path
    count: int
    shortcut_count: int = 0


def validate_component(value: str, label: str = "Nom") -> str:
    if not isinstance(value, str) or not value:
        raise ValidationError(f"{label} : renseignez une valeur.")
    value = unicodedata.normalize("NFC", value)
    if value in (".", "..") or value.endswith((".", " ")):
        raise ValidationError(f"{label} : le nom ne peut pas se terminer par un point ou un espace.")
    if value != value.strip():
        raise ValidationError(f"{label} : retirez les espaces au début et à la fin.")
    if INVALID_CHARS.search(value):
        raise ValidationError(
            f'{label} : les caractères < > : " / \\ | ? * et les retours à la ligne sont interdits.'
        )
    if RESERVED_NAMES.match(value):
        raise ValidationError(f"{label} : « {value} » est un nom réservé par Windows.")
    if len(value.encode("utf-16-le")) // 2 > 255:
        raise ValidationError(f"{label} : le nom est trop long.")
    return value


def project_name(number: str, name: str) -> str:
    number = validate_component(number.strip(), "Numéro d'affaire")
    name = validate_component(name.strip(), "Nom du dossier")
    return validate_component("_".join(f"{number} {name}".split()), "Nom final du dossier")


def load_model(path: Path) -> Model:
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError) as exc:
        raise ValidationError(f"Impossible de lire le modèle d'arborescence : {exc}") from exc
    if not isinstance(data, dict) or data.get("schema_version") != 1:
        raise ValidationError("Le format du modèle d'arborescence n'est pas reconnu.")

    def parse_list(items: object, depth: int) -> tuple[Folder, ...]:
        if not isinstance(items, list):
            raise ValidationError("Le modèle doit contenir une liste de dossiers.")
        seen: set[str] = set()
        result = []
        for item in items:
            if not isinstance(item, dict):
                raise ValidationError("Un dossier du modèle est invalide.")
            name = validate_component(item.get("name"), "Dossier du modèle")
            key = name.casefold()
            if key in seen:
                raise ValidationError(f"Le modèle contient un doublon : {name}.")
            seen.add(key)
            children = item.get("children", [])
            if not isinstance(children, list):
                raise ValidationError("Les sous-dossiers du modèle doivent être une liste.")
            if depth == MAX_DIRECTORY_DEPTH and children:
                raise ValidationError("Le modèle dépasse les quatre niveaux autorisés, dossier parent inclus.")
            result.append(Folder(name, parse_list(children, depth + 1) if children else ()))
        return tuple(result)

    folders = parse_list(data.get("folders"), 1)
    if not folders:
        raise ValidationError("Le modèle ne contient aucun dossier.")
    declared = data.get("shortcuts", [])
    if not isinstance(declared, list):
        raise ValidationError("Les raccourcis du modèle doivent former une liste.")

    def relative_path(parts):
        if not isinstance(parts, list) or not parts:
            raise ValidationError("Le chemin du raccourci doit être interne au projet.")
        return Path(*(validate_component(part, "Chemin du raccourci") for part in parts))

    directories = {Path("."), *_directory_paths(folders, Path("."))}
    shortcuts = []
    taken = {path.as_posix().casefold() for path in directories}
    for item in declared:
        if not isinstance(item, dict):
            raise ValidationError("Un raccourci du modèle est invalide.")
        path = relative_path(item.get("path"))
        target = relative_path(item.get("target"))
        if path.suffix.casefold() != ".lnk" or path.parent not in directories or target not in directories:
            raise ValidationError("Le raccourci doit relier deux emplacements du modèle.")
        key = path.as_posix().casefold()
        if key in taken:
            raise ValidationError(f"Le modèle contient un doublon : {path}.")
        taken.add(key)
        shortcuts.append(Shortcut(path, target))
    return Model(str(data.get("name", "Dossier projet")), str(data.get("version", "1")), folders, tuple(shortcuts))


def clean_destination(value: str) -> str:
    value = value.strip()
    if len(value) >= 2 and value[0] == value[-1] == '"':
        value = value[1:-1]
    if not value:
        raise ValidationError("Choisissez le dossier de destination.")
    if re.match(r"^[a-z][a-z0-9+.-]*://", value, re.I):
        raise ValidationError(
            "Indiquez un chemin de dossier Windows (M:\\Affaires ou \\\\Serveur\\Partage), pas une adresse web."
        )
    if any(ord(char) < 32 for char in value):
        raise ValidationError("Le chemin de destination contient un caractère non autorisé.")
    if os.name == "nt" and value.startswith(("\\\\?\\", "\\\\.\\")):
        raise ValidationError("Utilisez un chemin Windows classique ou un partage réseau.")
    return value


def build_plan(model: Model, destination: str, number: str, name: str) -> CreationPlan:
    """Valide sans écrire. Appeler hors du fil graphique pour les chemins réseau."""
    final_name = project_name(number, name)
    destination_path = Path(clean_destination(destination))
    if not destination_path.is_absolute():
        raise ValidationError("Le dossier de destination doit être un chemin complet.")
    try:
        if not destination_path.is_dir():
            raise ValidationError("Le dossier de destination est introuvable ou inaccessible. Vérifiez le chemin et votre connexion au partage.")
    except OSError as exc:
        raise ValidationError(f"Le dossier de destination est inaccessible : {exc}") from exc
    root = destination_path / final_name
    # Le test lexists inclut les liens symboliques, même cassés.
    if os.path.lexists(root):
        raise ValidationError(
            f"Un fichier ou dossier porte déjà ce nom :\n{root}\n\nAucun dossier existant n'a été modifié. Choisissez un autre nom."
        )
    directories = [root, *_directory_paths(model.folders, root)]
    shortcuts = tuple(Shortcut(root / entry.path, root / entry.target) for entry in model.shortcuts)
    paths = [*directories, *(entry.path for entry in shortcuts)]
    if any(len(str(path).encode("utf-16-le")) // 2 > MAX_PATH_UNITS for path in paths):
        raise ValidationError(
            "Le chemin final est trop long (maximum 240 caractères pour la compatibilité Windows). "
            "Raccourcissez le nom de l'affaire ou choisissez une destination moins profonde."
        )
    return CreationPlan(destination_path, root, tuple(directories), shortcuts)


def _create_shortcut(shortcut: Shortcut) -> None:
    if os.name == "nt":
        from PySide6.QtCore import QFile

        target = QFile(str(shortcut.target))
        # Le Shell Windows écrit le .lnk en local. La copie utilise ensuite
        # le chemin UNC natif et garantit qu'aucun fichier n'est écrasé.
        with tempfile.TemporaryDirectory(prefix="techprocess-raccourci-") as directory:
            local = Path(directory) / "dossier.lnk"
            if not target.link(str(local)):
                raise OSError(target.errorString())
            content = local.read_bytes()
        created = False
        try:
            with shortcut.path.open("xb") as output:
                created = True
                output.write(content)
        except OSError:
            if created:
                shortcut.path.unlink(missing_ok=True)
            raise
    else:
        shortcut.path.symlink_to(os.path.relpath(shortcut.target, shortcut.path.parent), target_is_directory=True)


def create_project(
    model: Model,
    destination: str,
    number: str,
    name: str,
    on_progress: Callable[[int, int], None] | None = None,
) -> CreationResult:
    plan = build_plan(model, destination, number, name)
    created: list[Path] = []
    created_shortcuts: list[Path] = []
    total = len(plan.directories) + len(plan.shortcuts)
    element = plan.root
    try:
        for directory in plan.directories:
            element = directory
            # mkdir exclusif : deux utilisateurs ne peuvent pas fusionner leurs créations.
            directory.mkdir(exist_ok=False)
            created.append(directory)
            if on_progress:
                on_progress(len(created), total)
        for shortcut in plan.shortcuts:
            element = shortcut.path
            _create_shortcut(shortcut)
            created_shortcuts.append(shortcut.path)
            if on_progress:
                on_progress(len(created) + len(created_shortcuts), total)
    except OSError as exc:
        retained = []
        for shortcut in reversed(created_shortcuts):
            try:
                shortcut.unlink(missing_ok=True)
            except OSError:
                retained.append(shortcut)
        # rmdir ne supprime que des dossiers vides. Aucun fichier n'est effacé.
        for directory in reversed(created):
            try:
                directory.rmdir()
            except FileNotFoundError:
                pass
            except OSError:
                retained.append(directory)
        if isinstance(exc, FileExistsError):
            reason = "Un dossier de ce nom vient d'être créé par une autre opération. La création a été arrêtée."
        elif isinstance(exc, PermissionError):
            reason = "Vous n'avez pas les droits nécessaires pour créer les dossiers à cet emplacement."
        else:
            reason = f"La création a été interrompue : {exc}"
        reason += f"\n\nChemin concerné :\n{element}"
        if retained:
            reason += f"\n\nUne structure partielle subsiste dans :\n{plan.root}\nLes dossiers non vides ont été conservés."
        elif created:
            reason += "\n\nLes dossiers vides créés par cette tentative ont été retirés."
        raise CreationError(reason, tuple(retained)) from exc
    return CreationResult(plan.root, len(created), len(created_shortcuts))
