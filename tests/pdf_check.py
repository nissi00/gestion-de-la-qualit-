"""Lecture PDF en mémoire, avec cycle de chargement Qt explicite sous Windows."""
from contextlib import contextmanager
from pathlib import Path
import os
import time
from PySide6.QtCore import QByteArray, QBuffer, QIODevice
from PySide6.QtGui import QFontDatabase, QGuiApplication
from PySide6.QtPdf import QPdfDocument
from PySide6.QtTest import QTest
from shiboken6 import delete


_fonts_loaded = False


def ensure_pdf_fonts():
    global _fonts_loaded
    if _fonts_loaded or os.name != 'nt' or QGuiApplication.platformName() != 'offscreen':
        return
    # Le backend offscreen Windows emploie FreeType plutôt que l'annuaire des
    # polices natif. Charger explicitement les polices système pour tester du
    # vrai texte PDF ; l'application de bureau utilise le backend Windows normal.
    directory = Path(os.environ.get('WINDIR', r'C:\Windows')) / 'Fonts'
    for filename in ('segoeui.ttf', 'segoeuib.ttf'):
        path = directory / filename
        if not path.is_file() or QFontDatabase.addApplicationFont(str(path)) < 0:
            raise AssertionError('Police Windows indisponible pour le contrôle PDF : ' + str(path))
    _fonts_loaded = True


def wait_status(document, status):
    deadline = time.monotonic() + 5
    while document.status() != status and time.monotonic() < deadline:
        if document.status() == QPdfDocument.Status.Error:
            raise AssertionError(f'Lecture PDF impossible : {document.error()}')
        QTest.qWait(10)
    if document.status() != status:
        raise AssertionError(f'Statut PDF attendu : {status}, obtenu : {document.status()}')


@contextmanager
def loaded_pdf(path):
    buffer = QBuffer(); buffer.setData(QByteArray(Path(path).read_bytes())); buffer.open(QIODevice.ReadOnly)
    document = QPdfDocument()
    try:
        document.load(buffer)
        wait_status(document, QPdfDocument.Status.Ready)
        yield document
    finally:
        document.close()
        delete(document)
        buffer.close()


def pdf_contents(path):
    with loaded_pdf(path) as document:
        return document.pageCount(), '\n'.join(document.getAllText(i).text() for i in range(document.pageCount()))
