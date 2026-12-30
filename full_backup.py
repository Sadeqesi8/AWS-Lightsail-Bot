"""Encrypted snapshot of the two persistent Compose mounts."""
import configparser
import getpass
import io
import os
from pathlib import Path
import sqlite3
import tarfile
import tempfile
import time

from backup import BackupError, cipher

HEADER = b"AWSFULL1"
LIMIT = 128 * 1024 * 1024
ROOTS = ('config', 'data')


def check(folder):
    settings, keys = (configparser.ConfigParser(interpolation=None) for _ in range(2))
    try:
        for obj, name in [(settings,'settings'), (keys,'credentials')]:
            with (folder/'config'/name).open() as f:
                obj.read_file(f)
        bot = settings['bot']
        if (':' not in bot['token'] or int(bot['owner']) <= 0 or int(bot['limit']) <= 0
                or set(settings['accounts']) != set(keys.sections())):
            raise ValueError()
        db = folder/'data/events.db'
        if db.exists():
            conn = sqlite3.connect(str(db))
            try:
                if conn.execute('PRAGMA quick_check').fetchone() != ('ok',):
                    raise ValueError()
            finally:
                conn.close()
    except (OSError, sqlite3.Error, configparser.Error, KeyError, ValueError):
        raise BackupError('Invalid bot configuration or database.') from None


def running(compose):
    return bool(compose('ps','--status','running','-q','bot',capture=True).strip())


def snapshot(compose):
    password = getpass.getpass('New full backup password (12+ characters): ')
    if len(password.strip()) < 12 or password != getpass.getpass('Repeat password: '):
        raise BackupError('Password too short or passwords differ.')
    salt, nonce = os.urandom(16), os.urandom(12)
    aes = cipher(password, salt)
    active = running(compose)
    raw = io.BytesIO()
    if active:
        compose('stop','bot')
    try:
        with tarfile.open(fileobj=raw,mode='w',dereference=True) as tar:
            def safe(entry):
                if not (entry.isfile() or entry.isdir()) or Path(entry.name).is_symlink():
                    raise BackupError('Unsupported file in config or data.')
                if raw.tell() + entry.size > LIMIT:
                    raise BackupError('Snapshot too large (128 MiB maximum).')
                return entry
            for name in ROOTS:
                if not Path(name).is_dir():
                    raise BackupError('Missing config or data directory.')
                tar.add(name,filter=safe)
    finally:
        if active:
            compose('start','bot')
    if raw.tell() > LIMIT:
        raise BackupError('Snapshot too large (128 MiB maximum).')
    folder = Path.home()/'awsbot-backups'
    folder.mkdir(mode=0o700,exist_ok=True)
    encrypted = aes.encrypt(nonce,raw.getvalue(),HEADER)
    with tempfile.NamedTemporaryFile(dir=folder,prefix=time.strftime('full-%Y%m%d-%H%M%S-'),
                                     suffix='.awsbot',delete=False) as out:
        out.write(HEADER+salt+nonce+encrypted)
        out.flush()
        os.fsync(out.fileno())
    print('Full backup:',out.name)
    print('Stop the source bot before starting the destination. Copy as ~/restore.awsbot.')
    return Path(out.name)


def unpack(stage):
    path = Path.home()/'restore.awsbot'
    if path.is_symlink() or not path.is_file():
        raise BackupError('Place a full backup at '+str(path))
    with path.open('rb') as f:
        blob = f.read(LIMIT+53)
    if not blob.startswith(HEADER) or not 52 < len(blob) <= LIMIT+52:
        raise BackupError('Expected full backup from option 16 (128 MiB maximum).')
    aes = cipher(getpass.getpass('Backup password: '),blob[8:24])
    from cryptography.exceptions import InvalidTag
    try:
        raw = aes.decrypt(blob[24:36],blob[36:],HEADER)
    except InvalidTag:
        raise BackupError('Wrong password or damaged full backup.') from None
    with tarfile.open(fileobj=io.BytesIO(raw),mode='r:') as tar:
        for item in tar:
            p = Path(item.name)
            if (not p.parts or p.parts[0] not in ROOTS or '..' in p.parts
                    or item.issparse() or not (item.isdir() or item.isfile())):
                raise BackupError('Unsafe archive entry.')
            target = stage/p
            if item.isdir():
                target.mkdir(mode=0o700,parents=True,exist_ok=True)
            else:
                target.parent.mkdir(parents=True,exist_ok=True)
                with target.open('xb') as f:
                    os.fchmod(f.fileno(),0o600)
                    f.write(tar.extractfile(item).read())
    if not all((stage/n).is_dir() for n in ROOTS):
        raise BackupError('Incomplete snapshot.')
    check(stage)


def restore(compose, fresh=False):
    for name in ROOTS:
        root = Path(name)
        if root.is_symlink() or not root.is_dir() or (fresh and any(root.iterdir())):
            raise BackupError('Expected plain config and data directories, empty for fresh install.')
    print('Full restore replaces all local bot settings, owner, credentials and data.')
    with tempfile.TemporaryDirectory(dir='.',prefix='.before-stage-') as tmp:
        stage = Path(tmp)
        unpack(stage)
        active = not fresh and running(compose)
        previous = Path(tempfile.mkdtemp(dir='.',prefix='.before-restore-'))
        if active:
            compose('stop','bot')
        try:
            for name in ROOTS:
                Path(name).rename(previous/name)
                (stage/name).rename(name)
            if active:
                compose('up','-d','--no-build','--force-recreate','bot')
                time.sleep(5)
                if not running(compose):
                    raise BackupError('Restored bot did not start.')
        except BaseException:
            for name in ROOTS:
                if (previous/name).exists():
                    if Path(name).exists():
                        Path(name).rename(stage/name)
                    (previous/name).rename(name)
            if active:
                compose('up','-d','--no-build','--force-recreate','bot')
            raise
        if fresh:
            for name in ROOTS:
                (previous/name).rmdir()
            previous.rmdir()
        else:
            print('Previous local data (private, unencrypted):',previous.resolve())
        print('Full restore complete.')
