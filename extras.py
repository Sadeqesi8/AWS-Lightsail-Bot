import ipaddress
import json
import re
import time
from pathlib import Path

import requests


def dns(arn, ip):
    path = Path("config/dns.json")
    if not path.exists() or not ip:
        return ""
    try:
        rule = json.loads(path.read_text()).get(arn)
        if not rule:
            return ""
        zone, record = rule["zone"], rule["record"]
        if not all(re.fullmatch("[a-fA-F0-9]{32}", s) for s in [zone, record]):
            raise ValueError()
        url = f"https://api.cloudflare.com/client/v4/zones/{zone}/dns_records/{record}"
        headers = {
            "Authorization": "Bearer " + Path("config/cf-token").read_text().strip()
        }
        for method in ("GET", "PATCH"):
            payload = (
                {"content": str(ipaddress.IPv4Address(ip))}
                if method == "PATCH"
                else None
            )
            r = requests.request(
                method,
                url,
                headers=headers,
                json=payload,
                timeout=10,
                allow_redirects=False,
            )
            r.raise_for_status()
            item = r.json()["result"]
            if item["type"] != "A" or item["name"] != rule["name"]:
                raise ValueError()
        if item["content"] != ip:
            raise ValueError()
        return "\nDNS ✅ " + rule["name"]
    except Exception:
        return "\n⚠️ به‌روزرسانی DNS تأیید نشد. رکورد را بررسی کن."


def alerts(accounts, client, usage, notify):
    while True:
        for a, account in accounts.items():
            try:
                path = Path("config/budgets.json")
                if not path.exists():
                    break
                limit = json.loads(path.read_text()).get(a)
                if (
                    not limit
                    or client(a, service="sts").get_caller_identity()["Account"]
                    != account
                ):
                    continue
                value = usage(a)
                if float(value["Amount"]) >= float(limit):
                    notify(
                        f"⚠️ {a} | هزینه ماه تا دیروز {value['Amount']} {value['Unit']} ≥ {limit}"
                    )
            except Exception:
                notify("خطا در بررسی هزینه " + a)
        time.sleep(86400)
