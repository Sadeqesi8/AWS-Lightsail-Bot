"""Apply a staged GitHub release to an existing installation."""
import fcntl
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time

FILES = """awsbot bootstrap.sh install.sh update.py bot.py core.py extras.py identity.py
monitoring.py full_backup.py backup.py setup.py ssh_setup.py requirements.txt Dockerfile .dockerignore""".split()

def docker(*args, capture=False):
    return subprocess.run(["docker",*args],check=True,text=True,
                          stdout=subprocess.PIPE if capture else None).stdout

def compose(*args,capture=False):
    return docker("compose",*args,capture=capture)

def active():
    return compose("ps","--status","running","-q","bot",capture=True).strip()

def update(src):
    for name in FILES:
        f=src/name
        if f.is_symlink() or not f.is_file() or Path(name).is_symlink():
            raise SystemExit("Invalid release path: "+name)
        if name.endswith(".py") or name=="awsbot":
            compile(f.read_bytes(),name,"exec")
    if all(Path(n).is_file() and Path(n).read_bytes()==(src/n).read_bytes() for n in FILES):
        print("Already up to date.")
        return
    old=active()
    if not old:
        raise SystemExit("Bot offline. Start it with option 8 before updating.")
    image,tag=docker("inspect","-f","{{.Image}} {{.Config.Image}}",old,capture=True).split()
    tmp_tag="awsbot-staged:"+str(time.time_ns())
    docker("build","-t",tmp_tag,str(src))
    try:
        docker("run","--rm","--network","none",tmp_tag,"python","-B","-c","import bot")
        backup=Path(tempfile.mkdtemp(prefix=".before-update-",dir="."))
        print("Source backup:",backup.resolve(),flush=True)
        for n in FILES:
            if Path(n).exists():
                shutil.copy2(n,backup/n)
        def put(source,n):
            tmp=backup/(".new-"+n)
            shutil.copy2(source,tmp)
            tmp.chmod(0o755 if n in ("awsbot","bootstrap.sh","install.sh") else 0o644)
            os.replace(tmp,n)
        try:
            for n in FILES:
                put(src/n,n)
            docker("tag",tmp_tag,tag)
            compose("up","-d","--no-build","--force-recreate","bot")
            time.sleep(6)
            cid=active()
            if not cid or docker("inspect","-f","{{.RestartCount}}",cid,capture=True).strip()!="0":
                raise RuntimeError("Startup failed")
        except BaseException:
            print("Restoring previous code and image.")
            for n in FILES:
                if (backup/n).exists():
                    put(backup/n,n)
                elif Path(n).exists():
                    Path(n).unlink()
            docker("tag",image,tag)
            compose("up","-d","--no-build","--force-recreate","bot")
            raise
        print("Update complete. Send /start in Telegram.")
    finally:
        subprocess.run(["docker","image","rm",tmp_tag],check=False)

if __name__=="__main__":
    os.umask(0o077)
    src=Path(__file__).resolve().parent
    os.chdir(sys.argv[1])
    if os.getuid()!=Path.cwd().stat().st_uid or not all(Path(n).is_file() for n in
            ("config/settings","config/credentials","compose.yaml","awsbot","bot.py","core.py")):
        sys.exit("Not an installed AWSBot owned by this user. No changes.")
    with open(".menu.lock","a") as lock:
        try:
            fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:
            sys.exit("Close other awsbot menus before updating.")
        update(src)
