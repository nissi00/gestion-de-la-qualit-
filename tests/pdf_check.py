"""Lecture PDF en mémoire, avec cycle de chargement Qt explicite sous Windows."""
from contextlib import contextmanager
from pathlib import Path
import time
from PySide6.QtCore import QByteArray, QBuffer, QIODevice
from PySide6.QtPdf import QPdfDocument
from PySide6.QtTest import QTest
from shiboken6 import delete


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
