import backup
import configparser
from identity import IdentityError, resolve
import getpass
import os
import re
import sys
from pathlib import Path

os.umask(0o077)
for d in ("data", "config"):
    Path(d).mkdir(exist_ok=True)
settings = configparser.ConfigParser(interpolation=None)
keys = configparser.ConfigParser(interpolation=None)
settings.read("config/settings")
keys.read("config/credentials")


def check(condition):
    if not condition:
        sys.exit("Invalid or duplicate input. No account added.")


telegram_only = sys.argv[1:] == ["--telegram-only"]
if "bot" not in settings:
    token = getpass.getpass("Telegram bot token: ").strip()
    owner = int(input("Telegram numeric user ID: "))
    limit = 20 if telegram_only else int(input("Max instances per account per region [20]: ") or 20)
    check(
        re.fullmatch(r"[0-9]+:[^\s:]+", token)
        and owner > 0
        and limit > 0
    )
    settings["bot"] = dict(token=token, owner=str(owner), limit=str(limit))
    settings["accounts"] = {}
if not telegram_only:
    a = input("New profile alias (lowercase) or /restore: ").strip()
    if a == "/restore":
        try:
            backup.restore(settings, keys)
        except (backup.BackupError, IdentityError) as error:
            sys.exit(str(error))
    else:
        check(re.fullmatch("[a-z][a-z0-9_-]{0,30}", a) and a not in keys and a not in settings["accounts"])
        access = getpass.getpass("AWS Access Key ID: ").strip()
        secret = getpass.getpass("AWS Secret Access Key: ").strip()
        session = getpass.getpass("AWS Session Token: ").strip() if access.startswith("ASIA") else ""
        print("Checking AWS account with STS ...",flush=True)
        try:
            account = resolve(access,secret,session)
        except IdentityError as error:
            sys.exit(str(error))
        if account in settings["accounts"].values():
            sys.exit("This AWS account is already registered. Use awsbot option 5 to replace keys.")
        print("Verified AWS account:",account)
        keys[a] = dict(aws_access_key_id=access, aws_secret_access_key=secret)
        if session:
            keys[a]["aws_session_token"] = session
        settings["accounts"][a] = account
backup.persist(settings, keys)
print("Saved. Start or restart the bot.")
