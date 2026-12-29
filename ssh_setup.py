import re
"""First boot on stock Ubuntu. No login password in User Data or SQLite."""
import base64
import hashlib
import secrets
import time
import warnings
import paramiko
from botocore.exceptions import ClientError

MODES={"key":"🔑 فقط کلید SSH","both":"🔐 کلید + پسورد (پیشنهادی)","password":"🔒 فقط پسورد"}

def launch(password, public_key=None):
    with warnings.catch_warnings():
        warnings.simplefilter("ignore",DeprecationWarning)
        import crypt
        hashed=crypt.crypt(password,crypt.mksalt(crypt.METHOD_SHA512,rounds=150000))
    if not hashed or not hashed.startswith('$6$'):
        raise RuntimeError("Password hashing unavailable")
    encoded=base64.b64encode(('ubuntu:'+hashed+'\n').encode()).decode()
    if public_key and not re.fullmatch(r'ssh-rsa [A-Za-z0-9+/]+=*',public_key):
        raise ValueError("Invalid public key")
    return r"""#!/bin/bash
set -euo pipefail
umask 077
id ubuntu >/dev/null
cfg=/etc/ssh/sshd_config
mkdir -p /run/sshd
cp -p "$cfg" /root/.awsbot-original-ssh
restore() {
    cp -p /root/.awsbot-original-ssh "$cfg"
    systemctl reload ssh || true
}
trap restore ERR
if [ -n 'PUBLIC_KEY' ]; then
    home=$(getent passwd ubuntu | cut -d: -f6)
    test ! -L "$home/.ssh"
    test ! -L "$home/.ssh/authorized_keys"
    install -d -m 700 -o ubuntu -g "$(id -gn ubuntu)" "$home/.ssh"
    auth="$home/.ssh/authorized_keys"
    touch "$auth"
    chmod 600 "$auth"
    chown ubuntu:"$(id -gn ubuntu)" "$auth"
    grep -qF 'PUBLIC_KEY' "$auth" || printf '\n%s\n' 'PUBLIC_KEY' >> "$auth"
fi
printf '%s' 'ENCODED_HASH' | base64 -d | chpasswd -e
printf '\nMatch User ubuntu\n    PasswordAuthentication yes\n    PubkeyAuthentication yes\n    AuthenticationMethods any\n' >> "$cfg"
/usr/sbin/sshd -t
effective=$(/usr/sbin/sshd -T -C user=ubuntu,host=localhost,addr=127.0.0.1)
grep -qx 'passwordauthentication yes' <<< "$effective"
grep -qx 'pubkeyauthentication yes' <<< "$effective"
systemctl reload ssh || systemctl restart ssh
trap - ERR
""".replace('ENCODED_HASH',encoded).replace('PUBLIC_KEY',public_key or '')

def prepare(public_key=None):
    password=secrets.token_urlsafe(18)
    script=launch(password,public_key)
    return password,script

class HostMismatch(Exception):
    pass

class Pinned(paramiko.MissingHostKeyPolicy):
    def __init__(self,values):
        self.allowed={v.strip().removeprefix('SHA256:').rstrip('=') for v in values if v}
    def missing_host_key(self,client,hostname,key):
        fp=base64.b64encode(hashlib.sha256(key.asbytes()).digest()).decode().rstrip('=')
        if fp not in self.allowed:
            raise HostMismatch()

def connect(ip,pins,password,pkey=None,username="ubuntu"):
    ssh=paramiko.SSHClient()
    ssh.set_missing_host_key_policy(Pinned(pins))
    try:
        ssh.connect(ip,username=username,password=password,pkey=pkey,allow_agent=False,
                    look_for_keys=False,timeout=5,banner_timeout=6,auth_timeout=7)
        return ssh
    except Exception:
        ssh.close()
        raise

def root(ssh,script):
    stdin,out,_=ssh.exec_command('sudo -n /bin/bash -s',timeout=15)
    stdin.write('set -eu\n'+script+'\n')
    stdin.channel.shutdown_write()
    if out.channel.recv_exit_status()!=0:
        raise RuntimeError("SSH settings not confirmed")

ONLY="""cfg=/etc/ssh/sshd_config
cp -p "$cfg" /root/.awsbot-both-ssh
tail -n 1 "$cfg" | grep -qx '    AuthenticationMethods any'
sed -i '$s/AuthenticationMethods any/AuthenticationMethods password/' "$cfg"
/usr/sbin/sshd -t
/usr/sbin/sshd -T -C user=ubuntu,host=localhost,addr=127.0.0.1 | grep -qx 'authenticationmethods password'
systemctl reload ssh"""
RESTORE="""cp -p /root/.awsbot-both-ssh /etc/ssh/sshd_config
/usr/sbin/sshd -t
systemctl reload ssh"""

def verify(client,x,password,mode):
    ip=x.get("publicIpAddress") or next(iter(x.get("ipv6Addresses",[]) or []),None)
    fallback="⚠️ ورود با رمز تأیید نشد. کلید SSH را نگه دار."
    if not ip or x.get("username")!="ubuntu":
        return fallback
    end=time.monotonic()+120
    pins=[]
    reason='اثر انگشت میزبان آماده نیست.'
    while time.monotonic()<end:
        try:
            if not pins:
                details=client.get_instance_access_details(instanceName=x["name"],protocol="ssh")["accessDetails"]
                pins=[k["fingerprintSHA256"] for k in details.get("hostKeys",[]) if k.get("fingerprintSHA256")]
                del details
                if not pins:
                    time.sleep(8)
                    continue
            ssh=connect(ip,pins,password)
            break
        except ClientError as error:
            code=error.response["Error"]["Code"]
            reason=code
            if "denied" in code.lower() or "unauthorized" in code.lower():
                return fallback+" مجوز GetInstanceAccessDetails در دسترس نیست."
        except HostMismatch:
            return fallback+" هویت میزبان یا روش ورود تأیید نشد."
        except paramiko.AuthenticationException:
            reason="سرور رمز را نپذیرفت."
        except (OSError,paramiko.SSHException,EOFError):
            reason="پورت ۲۲ یا ارتباط SSH از میزبان ربات را بررسی کن."
        except Exception:
            return fallback
        time.sleep(10)
    else:
        return fallback+" "+reason
    with ssh:
        if mode!="password":
            return "✅ ورود با رمز ubuntu تأیید شد."
        try:
            root(ssh,ONLY)
            with connect(ip,pins,password):
                return "✅ ورود فقط با رمز برای ubuntu فعال و تست شد."
        except Exception:
            try:
                root(ssh,RESTORE)
                return "⚠️ فقط پسورد تأیید نشد. حالت کلید و پسورد بازیابی شد."
            except Exception:
                return "⚠️ وضعیت نهایی SSH نامشخص است. قبل از بستن جلسه، اتصال را بررسی کن."


def verify_key(client,x,pkey):
    ip=x.get('publicIpAddress') or next(iter(x.get('ipv6Addresses') or []),None)
    user=x.get('username')
    if not ip or not user:
        return '⚠️ آدرس یا نام کاربر برای تست کلید موجود نیست.'
    for attempt in range(5):
        try:
            data=client.get_instance_access_details(instanceName=x['name'],protocol='ssh')['accessDetails']
            pins=[k['fingerprintSHA256'] for k in data.get('hostKeys',[]) if k.get('fingerprintSHA256')]
            del data
            if pins:
                with connect(ip,pins,None,pkey,user):
                    return '✅ ورود با کلید SSH برای '+user+' تأیید شد.'
            reason='اثر انگشت میزبان آماده نیست.'
        except HostMismatch:
            return '⚠️ اثر انگشت میزبان مطابقت ندارد. تست متوقف شد.'
        except ClientError as e:
            reason=e.response['Error']['Code']
            if 'denied' in reason.lower():
                break
        except paramiko.AuthenticationException:
            reason='سرور کلید را نپذیرفت.'
        except (OSError,EOFError,paramiko.SSHException):
            reason='ارتباط SSH از میزبان ربات برقرار نشد.'
        except Exception as e:
            reason=type(e).__name__
            break
        if attempt<4:
            time.sleep(6)
    return '⚠️ ورود با کلید تأیید نشد. '+reason
