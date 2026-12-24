"""Registre documentaire propre au projet et import sans écrasement."""
from __future__ import annotations

import hashlib
import re
import tempfile
from pathlib import Path

from PySide6.QtCore import Qt, Signal, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton, QTreeWidget,
    QTreeWidgetItem, QTableWidget, QTableWidgetItem, QFileDialog, QComboBox,
    QDialog, QFormLayout, QLineEdit, QTextEdit, QDialogButtonBox, QMessageBox,
    QHeaderView
)

from core import Error
from shared_files import EXTENSIONS, portable_folder
from folder_generator.core import MAX_DIRECTORY_DEPTH, CreationError, Folder, create_project, load_model, validate_component
from project_tools import demo_project_path
from windows_dragdrop import extract_virtual_files, has_virtual_files


MODEL_PATH = Path(__file__).parent / 'folder_generator' / 'structure.json'


class FileDropArea(QLabel):
    """Zone de dépôt pour fichiers locaux et fichiers virtuels Windows."""
    files_dropped = Signal(list)
    unsupported_drop = Signal(str)

    def __init__(self, parent=None):
        super().__init__('Déposez ici un fichier depuis l’Explorateur, Outlook, Teams ou une autre application\n(la source doit transmettre le fichier, pas seulement un lien)', parent)
        self.setAlignment(Qt.AlignCenter)
        self.setMinimumHeight(78)
        self.setAcceptDrops(True)
        self.setStyleSheet('QLabel { border: 2px dashed #9bb9c2; border-radius: 8px; padding: 12px; color: #426d79; background: #f3f8f8; }')

    def dragEnterEvent(self, event):
        mime = event.mimeData()
        supported = (has_virtual_files(mime) or mime.hasUrls() or mime.hasImage()
                     or mime.hasText() or mime.hasHtml())
        if event.possibleActions() & Qt.CopyAction and supported:
            event.setDropAction(Qt.CopyAction)
            event.accept()
        else:
            event.ignore()

    def dropEvent(self, event):
        if not event.possibleActions() & Qt.CopyAction:
            event.ignore()
            return
        event.setDropAction(Qt.CopyAction)
        mime = event.mimeData()
        paths = [url.toLocalFile() for url in mime.urls() if url.isLocalFile()] if mime.hasUrls() else []
        if paths:
            self.files_dropped.emit(paths)
            event.accept()
        elif has_virtual_files(mime):
            try:
                virtual_files = extract_virtual_files(mime)
                if not virtual_files:
                    raise ValueError('Aucun fichier exploitable n’a été transmis.')
                with tempfile.TemporaryDirectory(prefix='techprocess-depot-') as drop_dir:
                    staged = []
                    for name, content in virtual_files:
                        safe_name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', '_', Path(name).name).strip(' .')
                        if not safe_name or safe_name in ('.', '..'):
                            raise ValueError('La source a transmis un nom de fichier invalide.')
                        path = Path(drop_dir) / safe_name
                        with path.open('xb') as stream:
                            stream.write(content)
                        staged.append(str(path))
                    self.files_dropped.emit(staged)
                event.accept()
            except (OSError, ValueError) as exc:
                self.unsupported_drop.emit(str(exc))
                event.accept()
        else:
            if mime.hasImage():
                reason = 'L’image a été transmise sans fichier joint. Enregistrez-la, puis déposez le fichier depuis l’Explorateur.'
            else:
                reason = 'La source n’a pas transmis de fichier transférable. Enregistrez la pièce jointe, puis ajoutez le fichier.'
            self.unsupported_drop.emit(reason)
            event.accept()


class ProjectDocumentDialog(QDialog):
    """Métadonnées documentaires et choix du sous-dossier de copie."""
    def __init__(self, source: Path, folders: list[str], default_folder: str, parent=None):
        super().__init__(parent)
        self.setWindowTitle('Ajouter un document au projet')
        self.setMinimumWidth(500)
        form = QFormLayout(self)
        self.folder = QComboBox()
        self.folder.addItem('Choisir un dossier…', None)
        for path in folders:
            self.folder.addItem('Racine du projet' if path == '' else path, '__ROOT__' if path == '' else path)
        index = self.folder.findData('__ROOT__' if default_folder == '' else default_folder)
        if index > 0:
            self.folder.setCurrentIndex(index)
        self.title = QLineEdit(source.stem)
        self.doc_type = QComboBox()
        self.doc_type.setEditable(True)
        self.doc_type.addItems(['Plan', 'Note de calcul', 'Spécification', 'Compte rendu', 'Rapport', 'Offre', 'Commande', 'Autre'])
        self.doc_type.setCurrentText('Autre')
        self.reference = QLineEdit()
        self.revision = QLineEdit()
        self.notes = QTextEdit()
        self.notes.setMaximumHeight(80)
        form.addRow('Fichier source', QLabel(source.name))
        form.addRow('Dossier de destination *', self.folder)
        form.addRow('Désignation *', self.title)
        form.addRow('Type *', self.doc_type)
        form.addRow('Référence', self.reference)
        form.addRow('Indice / révision', self.revision)
        form.addRow('Notes', self.notes)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.button(QDialogButtonBox.Ok).setText('Copier et enregistrer')
        buttons.button(QDialogButtonBox.Cancel).setText('Annuler')
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        form.addRow(buttons)

    def accept(self):
        if self.folder.currentData() is None:
            QMessageBox.warning(self, 'Dossier requis', 'Choisissez le dossier du projet où classer le document.')
            return
        if not self.title.text().strip() or not self.doc_type.currentText().strip():
            QMessageBox.warning(self, 'Informations manquantes', 'La désignation et le type du document sont obligatoires.')
            return
        super().accept()

    def values(self):
        return {
            'folder': '' if self.folder.currentData() == '__ROOT__' else self.folder.currentData(),
            'title': self.title.text().strip(),
            'doc_type': self.doc_type.currentText().strip(),
            'reference': self.reference.text().strip(),
            'revision': self.revision.text().strip(),
            'notes': self.notes.toPlainText().strip(),
        }


class ProjectDocumentsPanel(QWidget):
    def __init__(self, api, pid: int, project: dict, demo: bool, parent=None):
        super().__init__(parent)
        self.api, self.pid, self.project, self.demo = api, pid, project, demo
        self.demo_folder = ''
        self.can_edit = self.manager = False
        self.root = ''
        self.documents = []
        self.folders: list[str] = []
        self._building_tree = False
        self._build_ui()
        self.refresh()

    def _build_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 16, 18, 18)
        header = QHBoxLayout()
        title = QLabel('REGISTRE DOCUMENTAIRE DU PROJET')
        title.setStyleSheet('font-weight: 700; color: #075574; font-size: 15px;')
        header.addWidget(title)
        header.addStretch()
        self.create_button = QPushButton('Créer structure de dossiers')
        self.create_button.clicked.connect(self.create_structure)
        header.addWidget(self.create_button)
        self.open_root_button = QPushButton('Ouvrir le dossier du projet')
        self.open_root_button.clicked.connect(self.open_root)
        header.addWidget(self.open_root_button)
        self.associate_button = QPushButton('Associer un dossier existant')
        self.associate_button.clicked.connect(self.associate_folder)
        header.addWidget(self.associate_button)
        self.refresh_button = QPushButton('Actualiser')
        self.refresh_button.clicked.connect(self.refresh_visible)
        header.addWidget(self.refresh_button)
        layout.addLayout(header)
        self.root_label = QLabel()
        self.root_label.setWordWrap(True)
        self.root_label.setStyleSheet('color: #63727b; padding: 4px 0;')
        layout.addWidget(self.root_label)
        self.drop_area = FileDropArea()
        self.drop_area.files_dropped.connect(self.import_files)
        self.drop_area.unsupported_drop.connect(self.show_drop_error)
        layout.addWidget(self.drop_area)
        actions = QHBoxLayout()
        self.add_button = QPushButton('+ Ajouter un fichier')
        self.add_button.clicked.connect(self.choose_files)
        actions.addWidget(self.add_button)
        self.destination_label = QLabel('Dossier sélectionné : aucun')
        self.destination_label.setStyleSheet('color: #63727b;')
        actions.addWidget(self.destination_label, 1)
        layout.addLayout(actions)
        split = QHBoxLayout()
        self.tree = QTreeWidget()
        self.tree.setHeaderLabel('Dossiers du projet')
        self.tree.setMinimumWidth(290)
        self.tree.itemSelectionChanged.connect(self._selection_changed)
        split.addWidget(self.tree, 1)
        self.table = QTableWidget(0, 7)
        self.table.setHorizontalHeaderLabels(['Désignation', 'Type', 'Référence', 'Indice', 'Fichier', 'Ajouté par', 'Date'])
        self.table.setSelectionBehavior(QTableWidget.SelectRows)
        self.table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.table.setAlternatingRowColors(True)
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        for col in range(1, 7):
            self.table.horizontalHeader().setSectionResizeMode(col, QHeaderView.ResizeToContents)
        self.table.cellDoubleClicked.connect(self.open_selected)
        split.addWidget(self.table, 3)
        layout.addLayout(split, 1)
        self.open_button = QPushButton('Ouvrir le fichier sélectionné')
        self.open_button.clicked.connect(self.open_selected)
        layout.addWidget(self.open_button, 0, Qt.AlignRight)

    def refresh(self):
        snapshot = self.api.request(f'/processes/{self.pid}/project-documents')
        self.root = snapshot.get('folder_root', '')
        self.demo_folder = snapshot.get('demo_folder', '')
        self.can_edit = bool(snapshot.get('can_edit'))
        self.manager = bool(snapshot.get('manager'))
        self.documents = snapshot.get('documents', [])
        self.root_label.setText(f'Dossier racine : {self.root}' if self.root else 'Aucun dossier racine associé à ce projet. Associez un dossier existant ou créez sa structure de dossiers.')
        self.associate_button.setVisible(not self.root and self.manager)
        self.create_button.setVisible(not self.root and self.manager)
        self.create_button.setEnabled(bool(self.project.get('case_number')))
        self.open_root_button.setVisible(bool(self.root))
        self.add_button.setEnabled(bool(self.root and self.can_edit))
        self.drop_area.setEnabled(bool(self.root and self.can_edit))
        self._load_folders()

    def refresh_visible(self):
        try:
            self.refresh()
        except Error as exc:
            QMessageBox.warning(self, 'Actualisation impossible', str(exc))

    def _existing_folders(self, template):
        def read(directory, reference, depth):
            by_name = {folder.name: (index, folder.children) for index, folder in enumerate(reference)}
            try:
                children = [path for path in directory.iterdir()
                            if not path.is_symlink() and path.is_dir() and path.resolve() == path]
            except (OSError, RuntimeError):
                return ()
            default = (len(by_name), ())
            children.sort(key=lambda path: (by_name.get(path.name, default)[0], path.name.casefold()))
            folders = []
            for path in children:
                preferred = by_name.get(path.name, default)[1]
                subfolders = read(path, preferred, depth - 1) if depth > 1 else ()
                folders.append(Folder(path.name, subfolders))
            return tuple(folders)

        try:
            return read(self._path(), template, MAX_DIRECTORY_DEPTH)
        except (Error, OSError, RuntimeError):
            return ()

    def _load_folders(self):
        previous_folder = self._selected_folder()
        self._building_tree = True
        self.tree.clear()
        self.folders = ['']
        all_items = QTreeWidgetItem(['Tous les documents'])
        self.tree.addTopLevelItem(all_items)
        root_item = QTreeWidgetItem(['Racine du projet'])
        root_item.setData(0, Qt.UserRole, '')
        self.tree.addTopLevelItem(root_item)
        try:
            model = load_model(MODEL_PATH)
        except (OSError, ValueError, RuntimeError):
            model = None
        selected_item = root_item if previous_folder == '' else None

        def add_folder(parent_item, folder, prefix=''):
            nonlocal selected_item
            path = f'{prefix}/{folder.name}' if prefix else folder.name
            item = QTreeWidgetItem([folder.name])
            item.setData(0, Qt.UserRole, path)
            parent_item.addChild(item)
            self.folders.append(path)
            if path == previous_folder:
                selected_item = item
            for child in folder.children:
                add_folder(item, child, path)
        folders = model.folders if model else ()
        if self.root:
            folders = self._existing_folders(folders)
        for folder in folders:
            add_folder(root_item, folder)
        root_item.setExpanded(True)
        self.tree.clearSelection()
        self.tree.setCurrentItem(selected_item or all_items)
        if selected_item is not None:
            self.tree.scrollToItem(selected_item)
        self._building_tree = False
        self._selection_changed()

    def _selection_changed(self):
        if self._building_tree:
            return
        folder = self._selected_folder()
        self.destination_label.setText('Dossier sélectionné : ' + (
            'Racine du projet' if folder == '' else folder or 'aucun'))
        self._load_documents(folder)

    def _load_documents(self, folder):
        visible = self.documents
        if folder is not None:
            prefix = folder + '/' if folder else ''
            visible = [
                doc for doc in self.documents
                if (doc['relative_path'].startswith(prefix) if prefix else '/' not in doc['relative_path'])
            ]
        self.table.setRowCount(len(visible))
        for row, doc in enumerate(visible):
            created = str(doc.get('created_at', ''))[:10]
            values = [doc.get('title', ''), doc.get('doc_type', ''), doc.get('reference', ''),
                      doc.get('revision', ''), doc.get('original_name', ''), doc.get('author_name', ''), created]
            for col, value in enumerate(values):
                item = QTableWidgetItem(str(value))
                item.setData(Qt.UserRole, doc.get('relative_path', ''))
                self.table.setItem(row, col, item)

    def _selected_folder(self):
        items = self.tree.selectedItems()
        return items[0].data(0, Qt.UserRole) if items else None

    def choose_files(self):
        paths, _ = QFileDialog.getOpenFileNames(self, 'Choisir les documents à ajouter')
        if paths:
            self.import_files(paths)

    def show_drop_error(self, reason):
        QMessageBox.warning(self, 'Dépôt non reconnu', reason)

    def import_files(self, paths):
        folder = self._selected_folder()
        for raw in paths:
            source = Path(raw)
            if not source.is_file():
                QMessageBox.warning(self, 'Fichier indisponible', f'Le fichier n’est pas accessible :\n{source}')
                continue
            if source.suffix.lower() not in EXTENSIONS:
                QMessageBox.warning(self, 'Format non accepté', f'{source.name}\n\nLes courriels .msg/.eml ne sont pas importés. Enregistrez d’abord la pièce jointe Outlook, puis sélectionnez le fichier enregistré.')
                continue
            self._import_one(source, folder)
        self.refresh_visible()

    def _import_one(self, source: Path, default_folder):
        dialog = ProjectDocumentDialog(source, self.folders, default_folder, self)
        if dialog.exec() != QDialog.Accepted:
            return
        values = dialog.values()
        try:
            digest = hashlib.sha256()
            size = 0
            with source.open('rb') as stream:
                for block in iter(lambda: stream.read(1024 * 1024), b''):
                    digest.update(block)
                    size += len(block)
                    if size > 2 * 1024 * 1024 * 1024:
                        raise Error('Le fichier dépasse la limite de 2 Go.')
            if size < 1:
                raise Error('Le fichier transmis est vide.')
            sha = digest.hexdigest()
            duplicate = next((doc for doc in self.documents if doc.get('sha256') == sha), None)
            if duplicate:
                QMessageBox.information(self, 'Fichier déjà enregistré', f'Ce fichier est déjà inscrit sous « {duplicate["title"]} ». Aucun doublon n’a été créé.')
                return
            folder = values.pop('folder')
            target_dir = self._path(folder)
            if not target_dir.is_dir():
                raise Error(f'Le dossier de destination n’existe pas ou n’est pas accessible :\n{target_dir}')
            target_name = validate_component(source.name, 'Nom de fichier')
            target = target_dir / target_name
            registered_paths = {str(d.get('relative_path', '')).replace('\\', '/').casefold() for d in self.documents}
            relative = '/'.join(part for part in (folder, target_name) if part)
            if target.exists() or relative.casefold() in registered_paths:
                answer = QMessageBox.question(self, 'Nom de fichier déjà utilisé',
                    f'Un fichier nommé « {target_name} » existe déjà dans ce dossier. Voulez-vous ajouter ce fichier comme une révision ?\n\nAucun fichier ne sera remplacé.',
                    QMessageBox.Yes | QMessageBox.Cancel, QMessageBox.Cancel)
                if answer != QMessageBox.Yes:
                    return
                if not values['revision']:
                    QMessageBox.warning(self, 'Indice requis', 'Renseignez un indice de révision dans la fiche documentaire.')
                    return
                safe_revision = ''.join(ch for ch in values['revision'] if ch.isalnum() or ch in '-_')
                if not safe_revision:
                    raise Error('L’indice doit contenir au moins une lettre ou un chiffre.')
                target_name = validate_component(f'{Path(target_name).stem}_R{safe_revision}{source.suffix}', 'Nom de fichier')
                target = target_dir / target_name
                relative = '/'.join(part for part in (folder, target_name) if part)
                if target.exists() or relative.casefold() in registered_paths:
                    raise Error(f'Le fichier de révision existe déjà : {target_name}. Choisissez un autre indice. Aucun fichier n’a été écrasé.')
            created = False
            copied_hash = hashlib.sha256()
            copied_size = 0
            try:
                with source.open('rb') as src, target.open('xb') as dst:
                    created = True
                    for block in iter(lambda: src.read(1024 * 1024), b''):
                        copied_hash.update(block)
                        copied_size += len(block)
                        if copied_size > size:
                            raise Error('Le fichier source a changé pendant sa copie.')
                        dst.write(block)
                if copied_hash.hexdigest() != sha or copied_size != size:
                    raise Error('Le fichier source a changé pendant sa copie. La copie a été annulée.')
            except FileExistsError:
                raise Error(f'Le fichier existe déjà : {target}. Aucun fichier n’a été écrasé.')
            except Exception:
                if created:
                    target.unlink(missing_ok=True)
                raise
            payload = {
                **values, 'folder_root': self.root, 'relative_path': relative,
                'original_name': target_name, 'sha256': sha, 'size': size,
            }
            try:
                self.api.request(f'/processes/{self.pid}/project-documents', payload)
            except Error as exc:
                if exc.status < 500:
                    target.unlink(missing_ok=True)
                    raise
                raise Error('La copie est conservée. Actualisez le registre pour vérifier son enregistrement.\n'
                            + str(target)) from exc
            QMessageBox.information(self, 'Document ajouté', f'Une copie a été ajoutée au projet :\n{target}\n\nLe fichier source est conservé.')
        except (Error, OSError, RuntimeError, ValueError) as exc:
            QMessageBox.warning(self, 'Importation impossible', str(exc))

    def _path(self, relative=''):
        root = demo_project_path(self.demo_folder, self.root) if self.demo else Path(self.root).resolve()
        target = root.joinpath(*relative.split('/')).resolve()
        if not target.is_relative_to(root):
            raise Error('Le chemin sort du dossier racine du projet.')
        return target

    def _associate(self, directory):
        path = str(demo_project_path(self.demo_folder, directory)) if self.demo else portable_folder(directory)
        if self.demo and Path(path) == Path(self.demo_folder):
            raise Error('Associez un sous-dossier réservé à ce projet.')
        self.api.request(f'/processes/{self.pid}/folder', {'path': path})

    def create_structure(self):
        destination = QFileDialog.getExistingDirectory(self, 'Choisir le dossier de destination', self.demo_folder)
        if not destination:
            return
        try:
            path = str(demo_project_path(self.demo_folder, destination)) if self.demo else portable_folder(destination)
            result = create_project(load_model(MODEL_PATH), path, self.project['case_number'], self.project['title'])
        except (CreationError, Error, OSError, ValueError) as exc:
            QMessageBox.warning(self, 'Création impossible', str(exc))
            return
        try:
            self._associate(str(result.root))
        except (Error, OSError) as exc:
            QMessageBox.warning(self, 'Association non confirmée',
                                f'La structure a été créée dans {result.root}.\n{exc}\n'
                                'Actualisez ou utilisez « Associer un dossier existant ».')
            self.refresh_visible()
            return
        self.refresh_visible()
        description = f'{result.count} dossiers créés.'
        if result.shortcut_count:
            description += f' Raccourcis créés : {result.shortcut_count}.'
        QMessageBox.information(self, 'Structure créée', f'{description}\n{result.root}')

    def associate_folder(self):
        directory = QFileDialog.getExistingDirectory(
            self, 'Sélectionner le dossier racine existant du projet', self.demo_folder)
        if directory:
            try:
                self._associate(directory)
                self.refresh_visible()
            except (Error, OSError) as exc:
                QMessageBox.warning(self, 'Association impossible', str(exc))

    def open_root(self):
        try:
            path = self._path()
            if not path.is_dir() or not QDesktopServices.openUrl(QUrl.fromLocalFile(str(path))):
                raise Error(f'Le dossier du projet n’est pas accessible :\n{path}')
        except (Error, OSError, RuntimeError) as exc:
            QMessageBox.warning(self, 'Dossier indisponible', str(exc))

    def open_selected(self, *_):
        row = self.table.currentRow()
        if row < 0 or not self.root:
            return
        try:
            path = self._path(self.table.item(row, 0).data(Qt.UserRole))
            if not path.is_file() or not QDesktopServices.openUrl(QUrl.fromLocalFile(str(path))):
                raise Error(f'Le fichier du registre n’est pas accessible :\n{path}')
        except (Error, OSError, RuntimeError) as exc:
            QMessageBox.warning(self, 'Fichier indisponible', str(exc))
