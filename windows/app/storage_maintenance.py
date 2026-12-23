"""Safe on-disk maintenance for MailPilot's SQLite files."""

from contextlib import closing
import gzip
import hashlib
import os
from pathlib import Path
import shutil
import sqlite3
import tempfile


DISK_RESERVE = 16 * 1024 * 1024
CHUNK_SIZE = 1024 * 1024


def sqlite_size(path):
    path = Path(path)
    size = 0
    for file in (path, path.with_name(path.name + '-wal')):
        try:
            size += file.stat().st_size
        except FileNotFoundError:
            continue
    return size


def can_rewrite_database(path, destination=None):
    """Allow space for both the SQLite copy and its replacement/archive."""
    path = Path(path)
    directory = Path(destination) if destination is not None else path.parent
    return shutil.disk_usage(directory).free >= 2 * sqlite_size(path) + DISK_RESERVE


def backup_database(database, backups_dir, progress=lambda _: None):
    """Keep one verified automatic database snapshot, alongside any user backups."""
    database = Path(database).resolve(strict=True)
    automatic = Path(backups_dir) / 'automatic'
    automatic.mkdir(parents=True, exist_ok=True)
    if not can_rewrite_database(database, automatic):
        raise RuntimeError('Недостаточно свободного места для резервной копии базы MailPilot.')
    latest = automatic / 'latest.sqlite3.gz'
    with tempfile.TemporaryDirectory(dir=automatic, prefix='snapshot-') as staging:
        staging = Path(staging)
        snapshot = staging / 'database.sqlite3'
        progress('Создаю снимок базы MailPilot')
        with closing(sqlite3.connect(database.as_uri() + '?mode=ro', uri=True)) as source:
            source.execute('VACUUM INTO ?', (str(snapshot),))
        with closing(sqlite3.connect(snapshot)) as copy:
            if copy.execute('PRAGMA quick_check').fetchall() != [('ok',)]:
                raise RuntimeError('Проверка резервной копии базы MailPilot не прошла.')

        progress('Сжимаю и проверяю резервную копию базы MailPilot')
        archive = staging / latest.name
        digest = hashlib.sha256()
        with snapshot.open('rb') as source, archive.open('wb') as destination:
            with gzip.GzipFile(filename='', fileobj=destination, mode='wb', mtime=0) as zipped:
                while chunk := source.read(CHUNK_SIZE):
                    digest.update(chunk)
                    zipped.write(chunk)
            destination.flush()
            os.fsync(destination.fileno())
        with gzip.open(archive, 'rb') as zipped:
            if hashlib.file_digest(zipped, 'sha256').digest() != digest.digest():
                raise RuntimeError('Проверка сжатой резервной копии базы MailPilot не прошла.')
        archive.replace(latest)
    return latest
