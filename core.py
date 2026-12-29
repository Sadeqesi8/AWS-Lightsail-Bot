import base64
import ipaddress
import os
import sqlite3
import threading
import time
from contextlib import contextmanager

from cryptography.hazmat.primitives import serialization as ser


class Notice(Exception):
    pass


def pages(method, field, **kwargs):
    while True:
        data = method(**kwargs)
        yield from data[field]
        if not data.get("nextPageToken"):
            break
        kwargs["pageToken"] = data["nextPageToken"]


def pem(value):
    raw = value.strip().encode()
    if not raw.startswith(b"-----"):
        raw = base64.b64decode(raw)
    key = (
        ser.load_pem_private_key
        if raw.startswith(b"-----")
        else ser.load_der_private_key
    )(raw, None)
    return key.private_bytes(
        ser.Encoding.PEM, ser.PrivateFormat.OpenSSH, ser.NoEncryption()
    )


def port(text):
    try:
        fields = text.lower().split()
        if len(fields)==2:
            fields.insert(1, "all")
        protocol, interval, source = fields
        if protocol=="all" and source=="dual" and interval=="all":
            return dict(protocol="all",fromPort=0,toPort=65535,cidrs=["0.0.0.0/0"],ipv6Cidrs=["::/0"])
        net=ipaddress.ip_network(source)
        targets={"cidrs" if net.version==4 else "ipv6Cidrs":[str(net)]}
        if protocol=="all":
            if interval not in ("all","1-65535","0-65535"):
                raise ValueError()
            return dict(protocol="all",fromPort=0,toPort=65535,**targets)
        if protocol in ("icmp","icmpv6","ping"):
            expected="icmp" if net.version==4 else "icmpv6"
            if protocol not in ("ping",expected):
                raise ValueError()
            if protocol=="ping" or interval=="ping":
                if interval not in ("all","ping"):
                    raise ValueError()
                lo,hi=(8,0) if net.version==4 else (128,0)
            elif interval=="all":
                lo,hi=-1,-1
            else:
                lo,hi=map(int,interval.split(":"))
                if not (-1<=lo<=255 and -1<=hi<=255):
                    raise ValueError()
            return dict(protocol=expected,fromPort=lo,toPort=hi,**targets)
        first, _, last = interval.partition("-")
        lo, hi = int(first), int(last or first)
        net = ipaddress.ip_network(source)
        if protocol not in ("tcp", "udp") or not 1 <= lo <= hi <= 65535:
            raise ValueError()
        return dict(
            protocol=protocol,
            fromPort=lo,
            toPort=hi,
            **{"cidrs" if net.version == 4 else "ipv6Cidrs": [str(net)]},
        )
    except ValueError:
        raise Notice("ورودی نامعتبر است. نمونه: tcp 443 0.0.0.0/0")


def db():
    conn = sqlite3.connect(os.getenv("DB", "data/events.db"), timeout=10)
    conn.execute(
        "CREATE TABLE IF NOT EXISTS events (ts TEXT, resource TEXT, action TEXT, detail TEXT)"
    )
    return conn


def log(resource, action, detail=""):
    with db() as c:
        c.execute(
            "INSERT INTO events VALUES(datetime('now'),?,?,?)",
            (resource, action, detail),
        )


def history(resource):
    with db() as c:
        return "\n".join(
            " ".join(row)
            for row in c.execute(
                "SELECT ts,action,detail FROM events WHERE resource=? ORDER BY rowid DESC LIMIT 20",
                (resource,),
            )
        )


guard = threading.Lock()
busy = set()


@contextmanager
def exclusive(resource):
    with guard:
        if resource in busy:
            raise Notice("عملیات دیگری روی این منبع در حال اجراست.")
        busy.add(resource)
    try:
        yield
    finally:
        with guard:
            busy.discard(resource)


def wait_for(read, state, ip=False, seconds=360):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        x = read()
        if x["state"]["name"] == state and (not ip or x.get("publicIpAddress")):
            return x
        time.sleep(5)
    raise Notice(
        "زمان انتظار تمام شد. وضعیت واقعی سرور را بررسی کن. اگر خاموش است Start را بزن."
    )


def change(client, name, arn, operation, progress):
    def read():
        x = client.get_instance(instanceName=name)["instance"]
        if x["arn"] != arn:
            raise Notice("شناسه سرور تغییر کرده. فهرست را تازه کن.")
        return x

    x = read()
    old = x.get("publicIpAddress") or "—"
    state = x["state"]["name"]
    if operation == "Change IP" and (x.get("isStaticIp") or old == "—"):
        raise Notice("برای تغییر IP باید IPv4 عمومی پویا داشته باشی.")
    if operation in ("Stop", "Change IP", "Reboot") and state != "running":
        raise Notice("سرور باید روشن باشد.")
    if operation == "Start" and state != "stopped":
        raise Notice("سرور باید خاموش باشد.")
    log(arn, operation, old)
    if operation == "Reboot":
        client.reboot_instance(instanceName=name)
        return "درخواست راه‌اندازی مجدد ثبت شد."
    if operation in ("Stop", "Change IP"):
        progress("در حال خاموش کردن سرور…")
        client.stop_instance(instanceName=name)
        wait_for(read, "stopped")
        if operation == "Stop":
            return "سرور خاموش شد. هزینه همچنان محاسبه می‌شود."
    progress("در حال روشن کردن و دریافت آدرس…")
    client.start_instance(instanceName=name)
    x = wait_for(read, "running", x.get("ipAddressType") != "ipv6")
    new = x.get("publicIpAddress") or ", ".join(x.get("ipv6Addresses", []))
    log(arn, "Running", new)
    result = "آدرس تغییر نکرد." if old == new else "سرور روشن شد."
    return f"{result}\nقبلی: {old}\nفعلی: {new}"
