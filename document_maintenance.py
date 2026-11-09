"""Retrait explicite des anciens dépôts, avec sauvegarde et reprise après interruption."""
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
import os
import secrets

from core import Error, Store, stamp
from backup import backup


@contextmanager
def server_lock(directory):
    """Même verrou pour le service central et sa maintenance locale."""
    file = open(Path(directory) / 'server-maintenance.lock', 'a+b')
    try:
        file.seek(0, os.SEEK_END)
        if file.tell() == 0:
            file.write(b'0')
            file.flush()
        file.seek(0)
        try:
            if os.name == 'nt':
                import msvcrt
                msvcrt.locking(file.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(file.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            raise Error('Le serveur ou une maintenance est actif. Arrêtez TechProcess-Serveur et TechProcess-Outlook avant de recommencer.', 409)
        yield
    finally:
        file.close()


def _stored_file(store, storage):
    # Ne supprime jamais un dossier complet, un lien symbolique ni un chemin externe.
    if (not storage or any(ch in storage for ch in '/\\:\x00') or storage in ('.', '..')
            or store.docs.is_symlink() or store.docs.resolve().parent != store.root):
        raise Error('Chemin d’une ancienne copie invalide. Nettoyage interrompu.')
    file = store.docs / storage
    if file.is_symlink() or file.resolve().parent != store.docs.resolve():
        raise Error('Une ancienne copie pointe hors du dossier documents. Nettoyage interrompu.')
    return file


def cleanup_legacy(directory, backup_dir=None):
    directory = Path(directory).resolve()
    if not (directory / 'tech_process.sqlite3').is_file():
        raise Error('Base Tech Process introuvable. Aucune suppression effectuée.')
    with server_lock(directory):
        store = Store(directory)
        output = None
        with store.connect() as c:
            c.execute('BEGIN IMMEDIATE')
            rows = c.execute('''SELECT d.storage,t.id AS tid,t.pid FROM documents d
                                JOIN tasks t ON t.id=d.tid''').fetchall()
            # Ne pas oublier une pièce jointe orpheline dans une ancienne base.
            if len(rows) != c.execute('SELECT COUNT(*) FROM documents').fetchone()[0]:
                raise Error('Anciennes pièces jointes sans tâche : nettoyage interrompu.')
            for row in rows:
                _stored_file(store, row['storage'])
            if rows:
                folder = Path(backup_dir) if backup_dir else directory.parent / 'sauvegardes'
                name = 'avant-liens-documents-' + datetime.now(timezone.utc).strftime('%Y%m%d-%H%M%S') + '-' + secrets.token_hex(3) + '.zip'
                output = backup(directory, folder / name)
                # Le ZIP cohérent contient la base et toutes les anciennes copies avant leur retrait.
                c.execute("INSERT OR REPLACE INTO document_settings(key,value) VALUES('legacy_backup',?)", (str(output),))
                c.executemany('INSERT OR IGNORE INTO legacy_cleanup_pending(storage) VALUES(?)', [(r['storage'],) for r in rows])
                c.execute('DELETE FROM documents')
                for tid in {r['tid'] for r in rows}:
                    c.execute('UPDATE tasks SET version=version+1 WHERE id=?', (tid,))
                for pid in {r['pid'] for r in rows}:
                    count = sum(r['pid'] == pid for r in rows)
                    store.audit(c, None, pid, f'Retrait de {count} ancienne(s) copie(s) déposée(s), après sauvegarde. Registre et fichiers partagés conservés.')
            c.execute("INSERT OR REPLACE INTO document_settings(key,value) VALUES('links_only',?)", (stamp(),))
        # Une interruption ici laisse une file persistante : le même appel reprend le nettoyage.
        with store.connect() as c:
            pending = [r[0] for r in c.execute('SELECT storage FROM legacy_cleanup_pending')]
            for storage in pending:
                file = _stored_file(store, storage)
                try:
                    file.unlink(missing_ok=True)
                except OSError:
                    continue
                c.execute('DELETE FROM legacy_cleanup_pending WHERE storage=?', (storage,))
            remaining = c.execute('SELECT COUNT(*) FROM legacy_cleanup_pending').fetchone()[0]
            saved = c.execute("SELECT value FROM document_settings WHERE key='legacy_backup'").fetchone()
        return {'ok': remaining == 0, 'removed_records': len(rows), 'pending_files': remaining,
                'backup': str(output) if output else saved[0] if saved else None}
