"""Portable, encrypted AWS profiles. Never copy Telegram configuration."""
import getpass
import json
import os
from pathlib import Path
import re
import tempfile
import time

HEADER = b"AWSBOT-1"
LIMIT = 8 * 1024 * 1024
ACCESS = "aws_access_key_id"
SECRET = "aws_secret_access_key"
TOKEN = "aws_session_token"


class BackupError(Exception):
    pass


def cipher(password, salt):
    try:
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM
        from cryptography.hazmat.primitives.kdf.scrypt import Scrypt
    except ImportError:
        raise BackupError("Install python3-cryptography with apt or run option 1.") from None
    kdf = Scrypt(salt=salt, length=32, n=2**16, r=8, p=1)
    return AESGCM(kdf.derive(password.encode()))


def validate(rows):
    if not isinstance(rows, dict) or not rows:
        raise BackupError("Empty or invalid account list.")
    ids = set()
    for alias, item in rows.items():
        if not (re.fullmatch("[a-z][a-z0-9_-]{0,30}", alias)
                and isinstance(item, list) and len(item) == 2):
            raise BackupError("Invalid profile.")
        number, keys = item
        if not (isinstance(number, str) and re.fullmatch("[0-9]{12}", number)
                and number not in ids and isinstance(keys, dict)
                and {ACCESS, SECRET} <= keys.keys() <= {ACCESS, SECRET, TOKEN}
                and all(isinstance(v, str) and re.fullmatch("[!-~]+", v) for v in keys.values())
                and (not keys[ACCESS].startswith("ASIA") or TOKEN in keys)):
            raise BackupError("Invalid or duplicate AWS account.")
        ids.add(number)


def export(settings, keys):
    rows = {a: [n, dict(keys[a])] for a, n in settings['accounts'].items()}
    validate(rows)
    raw = json.dumps(rows).encode()
    if len(raw) + 52 > LIMIT:
        raise BackupError("Backup exceeds 8 MiB.")
    password = getpass.getpass("New backup password (12+ characters): ")
    if len(password.strip()) < 12 or password != getpass.getpass("Repeat password: "):
        raise BackupError("Password too short or passwords differ.")
    salt, nonce = os.urandom(16), os.urandom(12)
    blob = HEADER + salt + nonce + cipher(password, salt).encrypt(nonce, raw, HEADER)
    folder = Path.home() / "awsbot-backups"
    folder.mkdir(mode=0o700, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=folder, prefix=time.strftime("%Y%m%d-%H%M%S-"),
                                     suffix=".awsbot", delete=False) as out:
        out.write(blob)
        out.flush()
        os.fsync(out.fileno())
    print("Encrypted AWS accounts:", len(rows), "File:", out.name)
    return out.name


def restore(settings, keys):
    from identity import resolve
    path = Path(input("Backup file path: ").strip()).expanduser()
    if not path.is_file():
        raise BackupError("Backup file not found.")
    with path.open("rb") as f:
        blob = f.read(LIMIT + 1)
    if not blob.startswith(HEADER) or not 52 < len(blob) <= LIMIT:
        raise BackupError("Invalid backup file or version.")
    aes = cipher(getpass.getpass("Backup password: "), blob[8:24])
    from cryptography.exceptions import InvalidTag
    try:
        rows = json.loads(aes.decrypt(blob[24:36], blob[36:], HEADER))
    except (InvalidTag, ValueError):
        raise BackupError("Wrong password or damaged backup.") from None
    validate(rows)
    accounts = settings['accounts']
    if set(accounts) != set(keys.sections()):
        raise BackupError("Destination profile mismatch.")
    pending = {}
    existing = set(accounts.values())
    for alias, (number, creds) in rows.items():
        if alias in accounts or number in existing:
            print("Skipped existing alias or account:", alias, number)
        else:
            pending[alias] = (number, creds)
    if not pending:
        raise BackupError("No new accounts.")
    print("Add profiles:", ", ".join(pending))
    if input("Type RESTORE to verify with AWS and import: ") != "RESTORE":
        raise BackupError("Restore cancelled.")
    for alias, (number, creds) in pending.items():
        print("Checking AWS identity:", alias, flush=True)
        if resolve(creds[ACCESS], creds[SECRET], creds.get(TOKEN, "")) != number:
            raise BackupError("AWS account ID mismatch.")
    for alias, (number, creds) in pending.items():
        accounts[alias] = number
        keys[alias] = creds
    return len(pending)


def persist(settings, keys, directory=Path('config')):
    """Stage both files before replacing either. Undo the first on failure."""
    credentials = directory / 'credentials'
    with tempfile.TemporaryDirectory(dir=directory) as folder:
        stage = Path(folder)
        for name, obj in [('credentials', keys), ('settings', settings)]:
            with (stage / name).open('x') as out:
                os.fchmod(out.fileno(), 0o600)
                obj.write(out)
                out.flush()
                os.fsync(out.fileno())
        old = stage / 'original'
        if credentials.exists():
            os.link(credentials, old)
        os.replace(stage / 'credentials', credentials)
        try:
            os.replace(stage / 'settings', directory / 'settings')
        except BaseException:
            if old.exists():
                os.replace(old, credentials)
            else:
                credentials.unlink()
            raise
