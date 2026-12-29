import monitoring
import configparser
import io
import os
import re
import secrets
import threading
import time
from datetime import datetime, timedelta, timezone
from functools import partial as P
from pathlib import Path

import boto3
import telebot
from botocore.config import Config
from botocore.exceptions import ClientError
from telebot import types as t

import extras
import ssh_setup
from core import db, Notice, change, exclusive, history, log, pages, pem, port, wait_for

buttons = {}
pending = {}
lock = threading.Lock()
session_lock = threading.Lock()
accounts = {}
cfg = Config(connect_timeout=6, read_timeout=20, retries={"total_max_attempts": 2})


def client(a, r="us-east-1", service="lightsail"):
    with session_lock:
        raw = boto3.Session(profile_name=a, region_name=r).client(service, config=cfg)
        return monitoring.Traced(raw,a,r,service)


from html import escape
from ipaddress import ip_address

def formatted(text):
    def mono(match):
        value=match.group()
        try:
            ip_address(value)
        except ValueError:
            return value
        return "<code>"+value+"</code>"
    return re.sub(r"(?<![\w:.])[0-9A-Fa-f:.]*[.:][0-9A-Fa-f:.]+(?![\w:.])",mono,escape(text,quote=False))

def hardware_lines(x):
    hw=x.get("hardware") or {}
    disks=[d for d in hw.get("disks") or [] if d.get("isSystemDisk") or d.get("isAttached") is not False]
    def quantity(value,unit):
        return f"{value:g} {unit}" if isinstance(value,(int,float)) and value>0 else "—"
    result=["CPU: "+quantity(hw.get("cpuCount"),"vCPU"),
            "RAM: "+quantity(hw.get("ramSizeInGb"),"GB")]
    system=[d for d in disks if d.get("isSystemDisk")]
    extra=[d for d in disks if d.get("isSystemDisk") is False]
    def capacity(devices):
        sizes=[d.get("sizeInGb") for d in devices]
        return quantity(sum(sizes) if sizes and all(sizes) else None,"GB")
    if system and len(system)+len(extra)==len(disks):
        result.append("System Disk: "+capacity(system))
        if extra:
            result.append("Extra Storage: "+capacity(extra))
    else:
        result.append("Storage: "+capacity(disks))
    return result


def card(label,x):
    ipv6=x.get("ipv6Addresses") or ["—"]
    return "\n".join([
        "🖥 "+label,
        "Status: "+x["state"]["name"],
        "OS: "+x.get("blueprintName",x.get("blueprintId","—")),
        "Plan: "+x.get("bundleId","—"),
        "",
        *hardware_lines(x),
        "",
        "Public IPv4: "+(x.get("publicIpAddress") or "—"),
        "Private IPv4: "+(x.get("privateIpAddress") or "—"),
        *["IPv6: "+addr for addr in ipv6],
        "",
        "SSH User: "+(x.get("username") or "—"),
        "SSH Key: "+(x.get("sshKeyName") or "—")
    ])

def initial_rules(policy,mode):
    if policy=="all" and mode=="dualstack":
        return [port("all dual")]
    sources={"dualstack":["0.0.0.0/0","::/0"],"ipv4":["0.0.0.0/0"],"ipv6":["::/0"]}
    return [port(policy+" "+source) for source in sources[mode]]

def rule_label(rule):
    proto=rule["protocol"]
    first,last=rule.get("fromPort"),rule.get("toPort")
    if proto=="all":
        name="All Traffic"
    elif proto in ("icmp","icmpv6"):
        name=("Ping" if first in (8,128) and last in (0,-1) else "ICMP") + f" {proto} {first}:{last}"
    else:
        name=proto+" "+(str(first) if first==last else f"{first}-{last}")
    return name+" • "+", ".join(rule.get("cidrs",[])+rule.get("ipv6Cidrs",[])+rule.get("cidrListAliases",[]))

# Navigation state is local to one Telegram worker. Each button carries
# only rendered screens, never instructions to replay the previous action.
view = threading.local()


def navigate(action, trail):
    view.trail = trail
    return action()


def previous():
    trail = getattr(view, "trail", ())
    if not trail:
        return home()
    view.trail = trail[:-1]
    menu(*trail[-1])


def render(title, kb):
    if not is_owner() and permissions(actor())!=view.grants:
        return
    text = formatted(title[:4050])
    target = getattr(view, "message_id", None)
    if target:
        try:
            bot.edit_message_text(text, actor(), target, parse_mode="HTML", reply_markup=kb)
            return
        except telebot.apihelper.ApiTelegramException as error:
            detail = str(error).lower()
            if "message is not modified" in detail:
                return
            if not any(reason in detail for reason in (
                "message to edit not found", "message can't be edited",
                "message_id_invalid", "message identifier is not specified"
            )):
                raise
    sent = bot.send_message(actor(), text, parse_mode="HTML", reply_markup=kb)
    view.message_id = sent.message_id


def menu(title, items=(), page=0, remember=True):
    items = list(items)
    kb = t.InlineKeyboardMarkup(row_width=1)
    now = time.monotonic()
    trail = getattr(view, "trail", ())
    # Never save confirmation screens, prompts or pagination callbacks.
    screen = (title, items, page)
    forward = (trail + (screen,))[-20:] if remember else trail

    def button(label, action, path):
        token = secrets.token_urlsafe(12)
        buttons[token] = (now + 900, P(navigate, action, path), actor(), getattr(view,"grants",("owner",)))
        return t.InlineKeyboardButton(label, callback_data=token)

    with lock:
        for token in list(buttons):
            if buttons[token][0] < now:
                del buttons[token]
        size = 12 if title.startswith("🖥 ") else 10
        for label, action in items[page:page + size]:
            path = trail if action is previous or "تازه‌سازی" in label else forward
            kb.add(button(label, action, path))
        nav = []
        if page:
            nav.append(button("صفحه قبل", P(menu, title, items, page-size, remember), trail))
        if page+size < len(items):
            nav.append(button("صفحه بعد", P(menu, title, items, page+size, remember), trail))
        if nav:
            kb.row(*nav)
        if trail:
            kb.row(button("🔙 بازگشت", previous, trail),
                   button("🏠 منوی اصلی", home, ()))
        elif not title.startswith("☁️ مدیریت Lightsail"):
            kb.add(button("🏠 منوی اصلی", home, ()))
    render(title, kb)


def ask(title, action):
    menu(title, remember=False)
    with lock:
        pending[actor()] = (time.monotonic()+180, action, view.message_id,
                          getattr(view, "trail", ()), getattr(view,"grants",("owner",)))


def confirm(title, action):
    menu(title, [("✅ تأیید", action), ("لغو", previous)], remember=False)


# Grants belong to this Telegram bot, its owner and an exact AWS account.
bot_identity = 0
ROLE_NAMES = {1:"👁 مشاهده",2:"⚙️ اپراتور",3:"🛠 مدیر سرور"}
ROLE_INFO = {
    1:"مشاهدهٔ مشخصات، IP، تاریخچه، مانیتورینگ و پلن‌ها",
    2:"مشاهده + روشن، خاموش، ریبوت و تغییر IP (شامل به‌روزرسانی DNS در صورت تنظیم)",
    3:"اپراتور + ساخت سرور، Snapshot و تغییر فایروال. امکان ایجاد هزینه و باز کردن دسترسی عمومی دارد. فایل‌های ورود فقط برای مالک ارسال می‌شوند."
}

def actor():
    if bot_identity and not hasattr(view,"uid"):
        raise Notice("نشست کاربر در دسترس نیست.")
    return getattr(view,"uid",owner)

def is_owner():
    return actor()==owner

def only_owner():
    if not is_owner():
        raise Notice("فقط مالک ربات اجازه دارد.")

def access_db():
    c=db()
    c.execute("""CREATE TABLE IF NOT EXISTS permissions (
        bot_id INTEGER, owner_id INTEGER, uid INTEGER, alias TEXT, aws TEXT,
        level INTEGER, generation TEXT, PRIMARY KEY(bot_id,owner_id,uid,alias))""")
    return c

def permissions(uid):
    if uid==owner:
        return ("owner",)
    with access_db() as c:
        return tuple(c.execute("SELECT alias,aws,level,generation FROM permissions WHERE bot_id=? AND owner_id=? AND uid=? ORDER BY alias",(bot_identity,owner,uid)))

def role(a):
    if is_owner():
        return 4
    rows=permissions(actor())
    if rows!=getattr(view,"grants",()):
        return 0
    return next((level for name,aws,level,_ in rows if name==a and accounts.get(a)==aws),0)

def require(a,level=1):
    if role(a)<level:
        raise Notice("دسترسی کافی نیست یا تغییر کرده. /start")

def audit(a,action,target):
    if is_owner() and not action.startswith("grant="):
        return
    log("admin:"+str(bot_identity)+":"+str(owner),f"{actor()} {a} {action}",str(target))

def admins():
    only_owner()
    with access_db() as c:
        users=list(c.execute("SELECT DISTINCT uid FROM permissions WHERE bot_id=? AND owner_id=? ORDER BY uid",(bot_identity,owner)))
    rows=[("➕ افزودن ادمین",P(ask,"آیدی عددی تلگرام شخص را وارد کن. با /id در چت خصوصی ربات می‌تواند شناسه خودش را ببیند.",parse_admin)),
          ("📜 گزارش درخواست‌ها",admin_history)]
    rows.extend(("👤 "+str(uid),P(admin_profile,uid)) for uid, in users)
    menu("👥 مدیریت ادمین‌ها | "+str(len(users)),rows)

def admin_history():
    only_owner()
    menu("درخواست‌های اخیر (UTC)\n"+history("admin:"+str(bot_identity)+":"+str(owner)))

def parse_admin(text):
    only_owner()
    if not re.fullmatch("[1-9][0-9]{0,15}",text) or int(text)>=2**52 or int(text) in (owner,bot_identity):
        raise Notice("آیدی عددی کاربر معتبر نیست یا متعلق به مالک یا خود ربات است.")
    admin_profile(int(text))

def admin_profile(uid):
    only_owner()
    current={a:(aws,level) for a,aws,level,_ in permissions(uid)}
    rows=[]
    if current:
        rows.append(("⛔ لغو تمام دسترسی‌ها",P(confirm,f"لغو تمام دسترسی‌های {uid}؟",P(set_grant,uid,None,0))))
    for a,aws in accounts.items():
        old=current.get(a)
        label=ROLE_NAMES[old[1]] if old and old[0]==aws else "بدون دسترسی"
        rows.append((a+" • "+label,P(pick_role,uid,a)))
    menu(f"👤 {uid}\nحساب موردنظر را انتخاب کن. برای چند حساب هر کدام را جدا تنظیم کن.",rows,remember=False)

def pick_role(uid,a):
    only_owner()
    rows=[]
    for level,name in ROLE_NAMES.items():
        summary=f"کاربر {uid}\nحساب {a} | {accounts[a]}\n{name}\n{ROLE_INFO[level]}\nتا زمان لغو، تمام سرورهای فعلی و آیندهٔ همین حساب در این سطح قابل دسترسی‌اند."
        rows.append((name,P(confirm,summary,P(set_grant,uid,a,level))))
    rows.append(("🚫 حذف دسترسی این حساب",P(confirm,f"حذف دسترسی {uid} به {a}؟",P(set_grant,uid,a,0))))
    menu(f"👤 {uid} | {a}\nسطح دسترسی را انتخاب کن.",rows,remember=False)

def set_grant(uid,a,level):
    only_owner()
    if uid in (owner,bot_identity) or not 0<uid<2**52 or level not in (0,1,2,3) or (a not in accounts and (level or a is not None)):
        raise Notice("درخواست معتبر نیست.")
    prefix=(bot_identity,owner,uid)
    with access_db() as c:
        if level:
            c.execute("INSERT OR REPLACE INTO permissions VALUES(?,?,?,?,?,?,?)",(*prefix,a,accounts[a],level,secrets.token_hex(16)))
        elif a is None:
            c.execute("DELETE FROM permissions WHERE bot_id=? AND owner_id=? AND uid=?",prefix)
        else:
            c.execute("DELETE FROM permissions WHERE bot_id=? AND owner_id=? AND uid=? AND alias=?",(*prefix,a))
    with lock:
        invalidate(uid)
    audit(a or "*","grant="+str(level),uid)
    view.trail=()
    menu(f"✅ تنظیمات {uid} ثبت شد. برای دریافت منوی جدید /start بزند.",
         [("👥 مدیریت ادمین‌ها",admins),("⚙️ ادامه تنظیم این کاربر",P(admin_profile,uid))],remember=False)

def invalidate(uid):
    pending.pop(uid,None)
    for token,item in list(buttons.items()):
        if item[2]==uid:
            buttons.pop(token,None)


def health(a=None):
    only_owner()
    if a:
        menu(watch.detail(a),[("🔄 تازه‌سازی",P(health,a))])
        return
    rows=[("🔄 تازه‌سازی",health)]
    for alias in accounts:
        rows.append((watch.detail(alias).splitlines()[0][:60],P(health,alias)))
    menu("📡 سلامت API | هر ۵ دقیقه\nبرای جزئیات حساب را انتخاب کن. تازه‌سازی آخرین نتیجه را نمایش می‌دهد.",rows)

def home():
    view.trail=()
    rows=[("👤 "+a,P(account,a)) for a in accounts if role(a)]
    if is_owner():
        rows.extend([("📡 سلامت API",health),("➕ افزودن حساب جدید",add_help),("👥 مدیریت ادمین‌ها",admins)])
    menu("☁️ مدیریت Lightsail | انتخاب حساب",rows)

def add_help():
    only_owner()
    menu("➕ افزودن حساب جدید\nروی میزبان ربات دستور awsbot را اجرا و گزینه ۲ را انتخاب کن. سپس /start بزن. کلیدها را در تلگرام نفرست.")


def account(a):
    require(a)
    ident = client(a, service="sts").get_caller_identity()["Account"]
    if ident != accounts[a]:
        raise Notice("شناسه واقعی AWS با حساب ثبت‌شده مطابقت ندارد.")
    level=role(a)
    rows=[("🟢 سرورهای فعال",P(fleet,a,True)),
          ("⏸ سرورهای خاموش و سایر وضعیت‌ها",P(fleet,a,False)),
          ("📦 پلن‌ها",P(regions,a,"plans"))]
    if level>=3:
        rows.insert(1,("➕ ساخت سرور جدید",P(regions,a,"create")))
    if level==4:
        rows.extend([("🌍 سرورهای هر ریجن",P(regions,a)),("🔑 کلیدهای SSH",P(regions,a,"keys")),
                     ("📋 قالب‌های ساخت",P(regions,a,"templates")),("💳 هزینه ماه جاری",P(cost,a))])
    if is_owner():
        rows.insert(2,("📊 سهمیه vCPU در EC2",P(quota_regions,a)))
    menu(f"{a} | AWS {ident}" if is_owner() else f"{a} | {ROLE_NAMES[level]}",rows)


EC2_STANDARD = "L-1216C47A"

def quota_regions(a):
    only_owner()
    # Use SDK endpoint metadata without calling restricted EC2 DescribeRegions.
    sdk = boto3.session.Session()
    available = set(sdk.get_available_regions("service-quotas")) & set(sdk.get_available_regions("ec2"))
    names = sorted(available, key=lambda n: (n != "us-east-1", n))
    rows = [(flag(n)+" "+n+(" • Virginia" if n=="us-east-1" else ""),P(quota_show,a,n)) for n in names]
    menu(a+" | سهمیه vCPU در EC2\\nریجن را انتخاب کن. وجود ریجن در فهرست به معنی داشتن دسترسی نیست.",rows)

def quota_show(a,r):
    only_owner()
    c=client(a,r,service="service-quotas")
    lines=[a+" | "+r,"EC2 • Running On-Demand Standard",EC2_STANDARD,""]
    errors=[]
    for label,method in [("AWS Default",c.get_aws_default_service_quota),
                         ("Applied account limit",c.get_service_quota)]:
        try:
            q=method(ServiceCode="ec2",QuotaCode=EC2_STANDARD).get("Quota") or {}
            value=q.get("Value")
            lines.append(label+"  •  "+(f"{value:g} vCPU" if value is not None else "اعلام نشده"))
        except Exception as e:
            lines.append(label+"  •  نامشخص")
            errors.append(label+"\\n"+monitoring.report(e))
    lines.extend(["","این اعداد سقف EC2 در همین ریجن هستند. ظرفیت باقی‌مانده و سهمیه Lightsail جدا هستند."])
    menu("\\n".join(lines+errors),[("🔄 تازه‌سازی",P(quota_show,a,r)),("🌐 انتخاب ریجن دیگر",P(quota_regions,a))])


def usage(a):
    today = datetime.now(timezone.utc).date()
    if today.day == 1:
        raise Notice("هنوز روز کاملی از ماه نگذشته است.")
    response = client(a, service="ce").get_cost_and_usage(
        TimePeriod={"Start": str(today.replace(day=1)), "End": str(today)},
        Granularity="MONTHLY",
        Metrics=["UnblendedCost"],
    )
    return response["ResultsByTime"][0]["Total"]["UnblendedCost"]


def cost(a):
    value = usage(a)
    menu(
        f"{a} | کل حساب تا پایان دیروز (تقریبی)\n{float(value['Amount']):.2f} {value['Unit']}"
    )


def region_list(a):
    return client(a).get_regions(includeAvailabilityZones=True)["regions"]


FLAGS = {
    "eu-west-1":"🇮🇪","eu-west-2":"🇬🇧","eu-west-3":"🇫🇷","eu-north-1":"🇸🇪",
    "eu-central-1":"🇩🇪","eu-central-2":"🇨🇭","eu-south-1":"🇮🇹","eu-south-2":"🇪🇸",
    "ap-south-1":"🇮🇳","ap-south-2":"🇮🇳","ap-southeast-1":"🇸🇬","ap-southeast-2":"🇦🇺",
    "ap-southeast-3":"🇮🇩","ap-southeast-4":"🇦🇺","ap-southeast-5":"🇲🇾",
    "ap-southeast-6":"🇳🇿","ap-southeast-7":"🇹🇭","ap-northeast-1":"🇯🇵",
    "ap-northeast-2":"🇰🇷","ap-northeast-3":"🇯🇵","ap-east-1":"🇭🇰","ap-east-2":"🇹🇼",
    "sa-east-1":"🇧🇷","af-south-1":"🇿🇦","ca-central-1":"🇨🇦","ca-west-1":"🇨🇦",
    "me-south-1":"🇧🇭","me-central-1":"🇦🇪","il-central-1":"🇮🇱","mx-central-1":"🇲🇽",
}

def flag(region):
    return "🇺🇸" if region.startswith("us-") else FLAGS.get(region,"🌐")


REGION_LABELS = {
    "us-east-1":"Virginia", "us-east-2":"Ohio", "eu-north-1":"Stockholm • Sweden",
    "eu-west-1":"Ireland", "eu-west-2":"London", "eu-west-3":"Paris",
    "eu-central-1":"Frankfurt", "eu-south-2":"Spain", "us-west-2":"Oregon",
    "ap-east-1":"Hong Kong", "ap-south-1":"Mumbai", "ap-southeast-1":"Singapore",
    "ap-southeast-2":"Sydney", "ap-southeast-3":"Jakarta", "ap-southeast-5":"Malaysia",
    "ap-northeast-1":"Tokyo", "ap-northeast-2":"Seoul", "ca-central-1":"Canada",
    "sa-east-1":"São Paulo",
}

def region_catalog():
    # SDK metadata only. No API calls or account-wide access probes.
    names=boto3.session.Session().get_available_regions("lightsail")
    first=["us-east-2","eu-north-1","us-east-1"]
    return sorted(names,key=lambda n:(first.index(n) if n in first else len(first),n))

def zone_matches(r,z):
    return isinstance(z,str) and bool(re.fullmatch(re.escape(r)+r"[a-z]",z))

def target_zones(c,r):
    response=c.get_regions(includeAvailabilityZones=True)
    ready=set()
    blocked=set()
    for item in response.get("regions",[]):
        if item.get("name")!=r:
            continue
        for az in item.get("availabilityZones") or []:
            name=az.get("zoneName")
            if zone_matches(r,name):
                state=(az.get("state") or "available").strip().lower()
                (ready if state=="available" else blocked).add(name)
    if ready-blocked:
        return sorted(ready-blocked),False
    # Only use observed, local Lightsail zones when AWS omits zone data.
    if blocked:
        return [],False
    for server in pages(c.get_instances,"instances"):
        loc=server.get("location") or {}
        name=loc.get("availabilityZone")
        if loc.get("regionName",r)==r and zone_matches(r,name):
            ready.add(name)
    return sorted(ready),bool(ready)

from concurrent.futures import ThreadPoolExecutor
from collections import Counter

creation_denials={}
denial_lock=threading.Lock()

def denial_key(a,r):
    return (a,accounts.get(a),r)

def creation_candidate(a,r,owner_menu):
    with denial_lock:
        if creation_denials.get(denial_key(a,r),0)>time.monotonic():
            return "رد اخیر ساخت"
    try:
        c=client(a,r)
        if not target_zones(c,r)[0]:
            return "بدون ناحیه"
        if sum(1 for _ in pages(c.get_instances,"instances"))>=limit:
            return "سقف ربات"
        powers=[i.get("minPower",0) for i in pages(c.get_blueprints,"blueprints")
                if i["isActive"] and i["platform"]=="LINUX_UNIX" and i["type"]=="os"]
        if not powers or not any(b["isActive"] and "LINUX_UNIX" in b["supportedPlatforms"]
                                 and b["power"]>=min(powers) for b in pages(c.get_bundles,"bundles")):
            return "بدون پلن سازگار"
        if owner_menu:
            c.get_key_pairs()
        return ""
    except ClientError as err:
        return err.response.get("Error",{}).get("Code") or "AWS error"
    except Exception as err:
        return type(err).__name__

def creation_menu(a):
    require(a,3)
    with exclusive("create-menu/"+a):
        render(a+" | در حال دریافت گزینه‌های ساخت…",None)
        names=region_catalog()
        with ThreadPoolExecutor(max_workers=5) as pool:
            outcomes=list(pool.map(P(creation_candidate,a,owner_menu=is_owner()),names))
    require(a,3)
    rows=[(flag(n)+" "+REGION_LABELS.get(n,"")+" • "+n,P(overview,a,{"name":n},"create"))
          for n,result in zip(names,outcomes) if not result]
    title=a+" | انتخاب ریجن ساخت"
    if rows:
        title+="\\nپیش‌نیازها فراهم است. مجوز نهایی هنگام ساخت مشخص می‌شود."
    else:
        title+="\\nفعلاً گزینه‌ای پیدا نشد."
    hidden=Counter(x for x in outcomes if x)
    if hidden:
        title+="\\nموارد پنهان‌شده: "+ "، ".join(f"{k} ({v})" for k,v in hidden.items())
    if "رد اخیر ساخت" in hidden:
        title+="\\nپس از رد ساخت، ریجن تا ۱۵ دقیقه پنهان می‌شود."
    menu(title,rows+[("🔄 تازه‌سازی",P(creation_menu,a))])


def regions(a,task="overview"):
    if task=="create":
        return creation_menu(a)
    require(a,{"plans":1,"create":3}.get(task,4))
    rows=[]
    for name in region_catalog():
        label=flag(name)+" "+REGION_LABELS.get(name,"")+" • "+name
        rows.append((label,P(overview,a,{"name":name},task)))
    menu(a+" | انتخاب ریجن",rows)


from functools import lru_cache
from concurrent.futures import ThreadPoolExecutor

_fleet_workers=ThreadPoolExecutor(max_workers=6,thread_name_prefix="fleet")

@lru_cache(maxsize=96)
def _fleet_client(a,account_id,r,window):
    # Reuse regional HTTP connections, never instance state.
    return client(a,r)

def _regional_servers(a,account_id,region):
    try:
        r=region["name"]
        c=_fleet_client(a,account_id,r,int(time.monotonic()//300))
        return [(x["state"]["name"],x["name"],x["arn"])
                for x in pages(c.get_instances,"instances")]
    except Exception:
        return None

def fleet(a, running):
    require(a)
    render("☁️ "+a+" | دریافت سرورها…",None)
    rows=[]
    active=stopped=changing=readable=0
    partial=False
    try:
        regions_now=region_list(a)
    except Exception:
        regions_now=[]
    fetch=P(_regional_servers,a,accounts.get(a))
    for region,items in zip(regions_now,_fleet_workers.map(fetch,regions_now)):
        if items is None:
            partial=True
            continue
        r=region["name"]
        readable+=1
        for state,name,arn in items:
            if state=="running":
                active+=1
            elif state=="stopped":
                stopped+=1
            else:
                changing+=1
            if (state=="running")==running:
                label=f"{flag(r)} {name} • {r}"
                if state not in ("running","stopped"):
                    label+=" • "+state
                rows.append((label,P(open_server,a,r,name,arn)))
    title="☁️ "+a
    if not readable:
        title+="\n⚠️ آمار سرورها در دسترس نیست."
    else:
        if partial:
            title+=" • ریجن‌های قابل‌دسترسی"
        title+=f"\n🟢 فعال  {active}     ⏸ خاموش  {stopped}"
        if changing:
            title+=f"\n🟡 سایر وضعیت‌ها  {changing}"
    require(a)
    menu(title,rows+[("🔄 تازه‌سازی",P(fleet,a,running))])


def entries_for(a,r,running=None):
    rows=[]
    c=client(a,r)
    for x in pages(c.get_instances,"instances"):
        state=x["state"]["name"]
        if running is not None and (state=="running")!=running:
            continue
        label=f"{flag(r)} {x['name']} • {r} • {state}"
        rows.append((label,P(open_server,a,r,x["name"],x["arn"])))
    return rows


def open_server(a,r,name,arn):
    Server(a,r,name,arn).show()


def overview(a,region,task="overview"):
    require(a,{"plans":1,"create":3}.get(task,4))
    r=region["name"]
    w=Wizard(a,r)
    def create():
        require(a,3)
        zones,observed=target_zones(w.c,r)
        title=a+" | "+flag(r)+" "+r+" | انتخاب Availability Zone"
        if observed:
            title+="\nناحیه از سرور موجود شناسایی شد. امکان ساخت جدید هنوز تأیید نشده."
        if not zones:
            title+="\nLightsail ناحیه قابل انتخاب برنگرداند. هیچ سروری ساخته نشد."
        menu(title,[(z,P(w.os_list,z)) for z in zones]+[("🔄 تازه‌سازی ناحیه‌ها",create)])
    actions={"create":create,"templates":w.templates,"plans":w.plans,"keys":w.keys}
    if task!="overview":
        return actions[task]()
    menu(a+"/"+flag(r)+" "+r,[
        ("➕ ساخت سرور",create),("📋 قالب‌ها",w.templates),
        ("📦 پلن‌ها",w.plans),("🔑 کلیدها",w.keys)] + entries_for(a,r))


def key_reference(a,r,name,file_id=None):
    # Only the Telegram handle of an private document is retained.
    with db() as c:
        c.execute("CREATE TABLE IF NOT EXISTS pem_refs (account TEXT,region TEXT,name TEXT,doc TEXT,PRIMARY KEY(account,region,name))")
        scope=(accounts[a],r,name)
        if file_id:
            c.execute("INSERT INTO pem_refs VALUES(?,?,?,?)",(*scope,file_id))
        row=c.execute("SELECT doc FROM pem_refs WHERE account=? AND region=? AND name=?",scope).fetchone()
        return row[0] if row else None


class Resource:
    def __init__(self, a, r):
        self.a, self.r = a, r
        self.label = a + "/" + r
        self.c = client(a, r)


class Server(Resource):
    def __init__(self, a, r, n, arn):
        super().__init__(a, r)
        self.n, self.arn = n, arn
        self.label += " / " + flag(r) + " " + n

    def read(self):
        require(self.a)
        x = self.c.get_instance(instanceName=self.n)["instance"]
        if x["arn"] != self.arn:
            raise Notice("سرور عوض شده است.")
        return x

    def show(self, note=""):
        x = self.read()
        title = card(self.label,x) + ("\n\n"+note if note else "")
        options = [
            (
                {"Start":"▶️ Start","Stop":"⏹ Stop","Reboot":"🔁 Reboot"}[op],
                P(
                    confirm,
                    self.label + " | " + op + "\nممکن است ارتباط قطع شود.",
                    P(self.power, op),
                ),
            )
            for op in ("Stop", "Start", "Reboot")
        ]
        level=role(self.a)
        rows=[
                ("🔄 تغییر IP و قطع موقت اتصال", P(self.power, "Change IP")),
                *options,
                ("🔑 دریافت SSH Key",P(confirm,self.label+"\nکلید خصوصی به این گفتگو فرستاده شود؟ فایل جدید بدون رمز است.",self.download_key)),
                ("🔄 تازه‌سازی", self.show),
                ("🛡 فایروال", self.firewall),
                ("🕘 تاریخچه UTC", lambda: menu(self.label + "\n" + history(self.arn))),
                ("📊 مانیتورینگ", self.metrics),
                (
                    "📸 Snapshot",
                    P(
                        confirm,
                        self.label + " | ساخت اسنپ‌شات هزینه دارد",
                        P(self.modify, "snapshot"),
                    ),
                ),
                (
                    "🗑 حذف",
                    P(
                        confirm,
                        self.label + " | حذف دائمی سرور و داده‌های محلی",
                        P(ask, "نام دقیق سرور را وارد کن: " + self.n, self.delete),
                    ),
                ),
        ]
        if level<4:
            rows=[row for row in rows if row[0] not in ("🔑 دریافت SSH Key","🗑 حذف")]
        if level<3:
            rows=[row for row in rows if row[0] not in ("🛡 فایروال","📸 Snapshot")]
        if level<2:
            rows=[row for row in rows if row[0] in ("🔄 تازه‌سازی","🕘 تاریخچه UTC","📊 مانیتورینگ")]
        menu(title,rows)

    def download_key(self):
        only_owner()
        x=self.read()
        name=x.get("sshKeyName")
        ref=key_reference(self.a,self.r,name) if name else None
        if not ref:
            raise Notice("نسخه‌ای از کلید خصوصی این سرور ثبت نشده. فایل اولیه را از پیام ساخت یا نسخه پشتیبان خودت بردار.")
        try:
            bot.send_document(owner,ref,caption=self.label+" | "+name+".pem",protect_content=False)
        except telebot.apihelper.ApiTelegramException:
            raise Notice("ارسال فایل از تلگرام انجام نشد. نسخه اولیه را بررسی کن.")
        log(self.arn,"PEM sent")
        view.trail=getattr(view,"trail",())[:-1]
        self.show("✅ فایل کلید ارسال شد.")

    def power(self, op):
        require(self.a,2)
        audit(self.a,op,self.label)
        with exclusive(self.arn):
            self.read()
            start = time.monotonic()
            render(self.label + " | " + op, None)

            def progress(text):
                try:
                    bot.edit_message_text(
                        formatted(self.label + "\n" + text), actor(), view.message_id, timeout=5, parse_mode="HTML"
                    )
                except Exception:
                    pass

            result = change(self.c, self.n, self.arn, op, progress)
            if op in ("Change IP", "Start") and Path("config/dns.json").exists():
                try:
                    result += extras.dns(self.arn, self.read().get("publicIpAddress"))
                except Exception:
                    result += "\nDNS بررسی نشد."
            menu(
                self.label + "\n" + result + f"\n{int(time.monotonic() - start)}s",
                [
                    ("مشاهده سرور", self.show),
                    ("تغییر مجدد IP", P(self.power, "Change IP")),
                ],
            )

    def delete(self, value):
        if value != self.n:
            raise Notice("نام یکسان نبود. حذف لغو شد.")
        self.modify("delete")

    def modify(self, action, rule=None):
        require(self.a,4 if action=="delete" else 3)
        audit(self.a,action,self.label)
        with exclusive(self.arn):
            self.read()
            require(self.a,4 if action=="delete" else 3)
            log(self.arn, action, str(rule or ""))
            if action == "delete":
                self.c.delete_instance(instanceName=self.n)
            elif action == "snapshot":
                self.c.create_instance_snapshot(
                    instanceName=self.n,
                    instanceSnapshotName="snap-" + secrets.token_hex(6),
                )
            else:
                method = (
                    self.c.open_instance_public_ports
                    if action == "open"
                    else self.c.close_instance_public_ports
                )
                method(instanceName=self.n, portInfo=rule)
            menu(
                self.label + " | درخواست ثبت شد: " + action,
                [] if action == "delete" else [("🛡 فایروال",self.firewall),("مشخصات سرور", self.show)],
            )

    def firewall(self):
        require(self.a,3)
        x=self.read()
        v4=x.get("ipAddressType")!="ipv6"
        v6=bool(x.get("ipv6Addresses")) or x.get("ipAddressType") in ("dualstack","ipv6")
        rows=[]
        if v4:
            rows.append(("🟢 Enable Ping • IPv4",P(self.open_rule,"ping 0.0.0.0/0")))
        if v6:
            rows.append(("🟢 Enable Ping • IPv6",P(self.open_rule,"ping ::/0")))
        if v4 and v6:
            rows.append(("🔓 Open All Traffic • IPv4 + IPv6",P(self.open_rule,"all dual")))
        if v4:
            rows.append(("🔓 Open All • IPv4",P(self.open_rule,"all 0.0.0.0/0")))
        if v6:
            rows.append(("🔓 Open All • IPv6",P(self.open_rule,"all ::/0")))
        rows.extend([
            ("➕ افزودن قانون",P(ask,"یک قانون وارد کن. نمونه‌ها:\ntcp 443 0.0.0.0/0\nudp 1000-1100 ::/0\nping 0.0.0.0/0\nicmpv6 ping ::/0\nall dual",self.open_rule)),
            ("🔄 تازه‌سازی قوانین",self.firewall),
            ("🖥 مشخصات سرور",self.show)])
        source = Path("config/firewall.txt")
        if source.exists():
            for line in source.read_text().splitlines():
                if line.strip() and not line.startswith("#"):
                    rows.append(("＋ " + line, P(self.open_rule, line)))
        rows.insert(0,("📋 قوانین فعال و بستن دسترسی",self.active_rules))
        menu(self.label+"\nفایروال ورودی Lightsail",rows)

    def active_rules(self):
        self.read()
        rows=[]
        for p in self.c.get_instance_port_states(instanceName=self.n)["portStates"]:
            if p["state"] != "open":
                continue
            rule = {
                k: p[k]
                for k in (
                    "fromPort",
                    "toPort",
                    "protocol",
                    "cidrs",
                    "ipv6Cidrs",
                    "cidrListAliases",
                )
                if k in p and p[k] != []
            }
            if rule.get("protocol")=="all":
                rule.update(fromPort=0,toPort=65535)
            rows.append(
                (
                    "بستن "+rule_label(rule),
                    P(
                        confirm,
                        self.label
                        + "\nبستن کل قانون ممکن است SSH را قطع کند\n"
                        + rule_label(rule)+"\nاگر قانون گسترده‌تری وجود داشته باشد دسترسی همچنان برقرار است.",
                        P(self.modify, "close", rule),
                    ),
                )
            )
        rows.append(("بازگشت به فایروال",self.firewall))
        menu(self.label + " | قوانین ورودی فعال", rows)

    def open_rule(self, text):
        rule = port(text)
        warning=""
        if rule["protocol"]=="all":
            warning="\n⚠️ تمام پورت‌ها و پروتکل‌ها از مبدأ مشخص‌شده مجاز می‌شوند. سرویس‌های مدیریتی هم ممکن است در دسترس عموم قرار بگیرند."
        confirm(self.label+"\nباز کردن دسترسی ورودی\n"+rule_label(rule)+warning,P(self.modify,"open",rule))

    def metrics(self):
        self.read()
        end = datetime.now(timezone.utc)
        lines = [self.label, "یک ساعت اخیر"]
        for metric, unit, stat in [
            ("CPUUtilization", "Percent", "Average"),
            ("NetworkIn", "Bytes", "Sum"),
            ("NetworkOut", "Bytes", "Sum"),
        ]:
            points = self.c.get_instance_metric_data(
                instanceName=self.n,
                metricName=metric,
                unit=unit,
                statistics=[stat],
                period=300,
                startTime=end - timedelta(hours=1),
                endTime=end,
            )["metricData"]
            values = [p[stat.lower()] for p in points if stat.lower() in p]
            value = (
                "—"
                if not values
                else (
                    f"{sum(values) / len(values):.1f}%"
                    if stat == "Average"
                    else f"{sum(values) / 1048576:.2f} MiB"
                )
            )
            lines.append(metric + " " + value)
        menu("\n".join(lines))


def ssh_message(label,name,password,instance=None):
    lines=["🔐 <b>SSH</b> • "+escape(label),
           "Server: <code>"+escape(name)+"</code>"]
    if instance is None:
        lines.append("در انتظار ساخت • تأیید راه‌اندازی را جداگانه بررسی کن.")
    else:
        addresses=[instance.get("publicIpAddress"),*(instance.get("ipv6Addresses") or [])]
        lines.extend("IP: <code>"+escape(ip)+"</code>" for ip in addresses if ip)
    lines.extend(["User: <code>ubuntu</code>", "Port: <code>22</code>",
                  "Password: <tg-spoiler>"+escape(password)+"</tg-spoiler>"])
    return "\n".join(lines)


class Wizard(Resource):
    def os_list(self, zone):
        images = pages(self.c.get_blueprints, "blueprints")
        rows=[(x["blueprintId"],P(self.plans,zone,x)) for x in images
              if x["isActive"] and x["platform"]=="LINUX_UNIX" and x["type"]=="os"]
        menu(self.label+(" | سیستم‌عامل" if rows else " | سیستم عامل لینوکس فعال پیدا نشد."),rows)

    def plans(self, zone=None, image=None):
        choices = []
        for b in pages(self.c.get_bundles, "bundles"):
            if not b["isActive"] or "LINUX_UNIX" not in b["supportedPlatforms"]:
                continue
            if image and image.get("minPower", 0) > b["power"]:
                continue
            label = f"${b['price']}/mo | {b['cpuCount']} CPU • {b['ramSizeInGb']} GB • {b['diskSizeInGb']} GB | {b['bundleId']}"
            if image:
                modes = (
                    ["ipv6"]
                    if b.get("publicIpv4AddressCount", 1) == 0
                    or "ipv6" in b["bundleId"].lower()
                    else ["dualstack", "ipv4"]
                )
                action = P(
                    menu,
                    label,
                    [
                        (mode, P(self.keys, (zone, image["blueprintId"], b, mode)))
                        for mode in modes
                    ],
                )
            else:
                action = P(
                    menu, label + f"\nTransfer: {b.get('transferPerMonthInGb')} GB"
                )
            choices.append((label, action))
        menu(self.label + (" | قیمت پایه ماهانه" if choices else " | پلن سازگار موجود نیست."), choices)

    def keys(self, plan=None):
        if not is_owner():
            require(self.a,3)
            if plan is None:
                raise Notice("فقط مالک می‌تواند کلیدها را مدیریت کند.")
            return self.name(plan,None,None)
        rows = [
            (
                "ساخت کلید جدید",
                P(self.choose, plan, None)
                if plan
                else P(
                    confirm,
                    self.label + " | ایجاد کلید و ارسال PEM بدون رمز",
                    P(self.new_key,True),
                ),
            )
        ]
        for k in pages(self.c.get_key_pairs, "keyPairs"):
            rows.append(
                (
                    k["name"],
                    P(self.choose, plan, k["name"])
                    if plan
                    else P(menu, k["name"] + "\n" + str(k.get("fingerprint"))),
                )
            )
        menu(self.label + " | کلید SSH", rows)

    def new_key(self, standalone=False, generated=None):
        require(self.a,4 if standalone else 3)
        name = "tg-" + secrets.token_hex(6)
        result = self.c.create_key_pair(keyPairName=name)
        file = io.BytesIO(pem(result["privateKeyBase64"]))
        if generated is not None:
            from cryptography.hazmat.primitives import serialization as ser
            from paramiko import RSAKey
            private=ser.load_ssh_private_key(file.getvalue(),None)
            generated["public"]=private.public_key().public_bytes(ser.Encoding.OpenSSH,ser.PublicFormat.OpenSSH).decode()
            generated["key"]=RSAKey(key=private)
        file.name = name + ".pem"
        sent = bot.send_document(
            owner,
            file,
            caption=self.label + " | " + name + " | OpenSSH • کلید خصوصی بدون رمز است. آن را محرمانه نگه دار.",
            protect_content=False,
        )
        key_reference(self.a,self.r,name,sent.document.file_id)
        if standalone:
            self.keys()
        return name

    def choose(self, plan, key):
        items = [("پیش‌فرض AWS • انتخاب ورود در مرحله بعد برای Ubuntu", P(self.name, plan, key, None))]
        for path in sorted(Path("config").glob("*.sh")):
            items.append((path.name, P(self.name, plan, key, path)))
        menu(self.label + " | اسکریپت راه‌اندازی", items)

    def name(self, plan, key, path):
        ask("نام سرور یا چند نام با فاصله (حداکثر ۵)", P(self.review, plan, key, path))

    def review(self, plan, key, path, text, auth=None):
        zone, image, b, mode = plan
        names = text.split()
        if (
            not 1 <= len(names) <= 5
            or len(set(names)) != len(names)
            or not all(
                re.fullmatch("[A-Za-z0-9][A-Za-z0-9-]{0,60}[A-Za-z0-9]", n)
                for n in names
            )
        ):
            raise Notice(
                "نام‌ها باید متمایز و ۲ تا ۶۲ حرف انگلیسی یا عدد باشند. خط تیره در وسط مجاز است."
            )
        require(self.a,3)
        if not is_owner():
            auth="key"
        ubuntu = image.lower().startswith("ubuntu")
        if auth is None and ubuntu and not path:
            menu("🔐 ورود به Ubuntu | "+text+
                 "\nدر حالت‌های دارای پسورد، رمز هر سرور در پیام خصوصی مالک به شکل اسپویلر ارسال می‌شود. کلید بازیابی را نگه دار."+
                 "\nدر حالت فقط پسورد، کلید پس از تست موفق رمز غیرفعال می‌شود. بررسی نیازمند GetInstanceAccessDetails و اتصال SSH از میزبان ربات است.",
                 [(ssh_setup.MODES[m],P(self.review,plan,key,path,text,m)) for m in ("both","key","password")],
                 remember=False)
            return
        auth=auth or "key"
        if auth!="key" and (not ubuntu or path):
            raise Notice("برای ساخت با رمز، Ubuntu و اسکریپت پیش‌فرض را انتخاب کن.")
        submit=P(self.create,auth=auth)
        args = dict(
            instanceNames=names,
            availabilityZone=zone,
            blueprintId=image,
            bundleId=b["bundleId"],
            ipAddressType=mode,
        )
        if path:
            args["userData"] = path.read_text()
        title = f"{self.label} • {zone}\n{text}\n{image} | {b['bundleId']} | {mode}\nSSH: {key or 'کلید جدید مشترک'}\nScript: {path or '—'}\nهزینه پایه مجموع: ${len(names) * b['price']:.2f}/ماه\nقوانین اولیه فایروال AWS اعمال می‌شود. توقف هزینه را قطع نمی‌کند."
        title+="\nسقف ربات برای همین ریجن اعمال می‌شود."
        title+="\nSSH Login: "+ssh_setup.MODES[auth]
        if auth!="key":
            title+="\n⚠️ پورت ۲۲ عمومی است. بعد از ساخت، دسترسی را به IP خودت محدود کن."
        elif path:
            title+="\nاسکریپت سفارشی انتخاب شده. تنظیم خودکار پسورد انجام نمی‌شود."
        if not is_owner():
            title+="\nفایل کلید فقط برای مالک ربات ارسال می‌شود."
        menu(
            title,
            [
                ("✅ ساخت با فایروال پیش‌فرض", P(submit, args, key)),
                ("ساخت با پینگ عمومی",P(confirm,title+"\nپینگ عمومی برای خانواده‌های IP فعال مجاز می‌شود.",P(submit,args,key,"ping"))),
                ("ساخت با Open All Traffic",P(confirm,title+"\n⚠️ تمام پورت‌ها و پروتکل‌ها روی IPهای فعال برای همه باز می‌شوند.",P(submit,args,key,"all"))),
                *([("ذخیره قالب بدون ساخت", P(self.save_template, plan, key, path))] if is_owner() else []),
                ("لغو", previous),
            ],remember=False,
        )

    def save_template(self, plan, key, path):
        only_owner()
        import json

        zone, image, b, mode = plan
        template = [zone, image, b["bundleId"], mode, key, str(path) if path else None]
        log(self.label, "template", json.dumps(template))
        menu("قالب ذخیره شد. برای استفاده، منوی ریجن را باز کن.")

    def templates(self):
        import json

        from core import db

        with db() as c:
            rows = c.execute(
                "SELECT DISTINCT detail FROM events WHERE resource=? AND action='template' ORDER BY rowid DESC LIMIT 40",
                (self.label,),
            ).fetchall()
        bundles = {
            b["bundleId"]: b
            for b in pages(self.c.get_bundles, "bundles")
            if b["isActive"]
        }
        options = []
        for row in rows:
            zone, image, bid, mode, key, path = json.loads(row[0])
            if bid in bundles:
                options.append(
                    (
                        f"{zone} {image} {bid} {mode} {key or 'new'}",
                        P(
                            self.name,
                            (zone, image, bundles[bid], mode),
                            key,
                            Path(path) if path else None,
                        ),
                    )
                )
        menu(self.label + " | قالب‌های ذخیره‌شده", options)

    def create(self, args, key, policy=None, auth="key"):
        require(self.a,3)
        if not is_owner() and (auth!="key" or key or "userData" in args):
            raise Notice("این روش ساخت فقط برای مالک فعال است.")
        audit(self.a,"create",str(args["instanceNames"]))
        args=dict(args)
        passwords={}
        receipts={}
        if auth not in ssh_setup.MODES or (auth!="key" and
            ("userData" in args or not args["blueprintId"].lower().startswith("ubuntu"))):
            raise Notice("حالت ورود معتبر نیست.")
        if not zone_matches(self.r,args.get("availabilityZone")):
            raise Notice("ناحیه با ریجن مقصد تطابق ندارد. دوباره انتخاب کن.")
        with exclusive("create/" + self.a):
            current=sum(1 for _ in pages(self.c.get_instances,"instances"))
            if current + len(args["instanceNames"]) > limit:
                raise Notice("سقف تعداد سرورها در این ریجن رد می‌شود.")
            generated={}
            args["keyPairName"] = key or self.new_key(generated=generated)
            batches=[]
            if auth=="key":
                batches.append(args)
            else:
                for name in args["instanceNames"]:
                    passwords[name],script=ssh_setup.prepare(generated.get("public"))
                    try:
                        receipts[name]=bot.send_message(
                            owner,ssh_message(self.label,name,passwords[name]),
                            parse_mode="HTML",disable_notification=True
                        ).message_id
                    except Exception:
                        raise Notice("ارسال اطلاعات SSH به مالک تأیید نشد. درخواست ساخت ارسال نشد.") from None
                    batches.append(dict(args,instanceNames=[name],userData=script))
            for batch in batches:
                try:
                    require(self.a,3)
                    reply=self.c.create_instances(**batch)
                    for op in reply["operations"]:
                        if op["status"]=="Failed":
                            error=ClientError({"Error":{"Code":op.get("errorCode","Failed"),"Message":op.get("errorDetails","")}},"CreateInstances")
                            error.aws_context=(self.a,self.r,"lightsail","CreateInstances")
                            raise error
                except Exception as error:
                    if isinstance(error,ClientError) and error.response.get("Error",{}).get("Code") in ("AccessDenied","AccessDeniedException","UnauthorizedOperation"):
                        with denial_lock:
                            creation_denials[denial_key(self.a,self.r)]=time.monotonic()+900
                    code=monitoring.report(error,is_owner())
                    raise Notice("ساخت کامل نشد. ممکن است بخشی از سرورها ساخته شده باشند. قبل از تکرار فهرست را بررسی کن. "+code) from None
        render(self.label + " | درخواست ثبت شد. منتظر راه‌اندازی…", None)
        completed = []
        for n in args["instanceNames"]:

            def read(n=n):
                try:
                    return self.c.get_instance(instanceName=n)["instance"]
                except ClientError as e:
                    if e.response["Error"]["Code"] != "NotFoundException":
                        raise
                    return {"state": {"name": "pending"}}

            x = wait_for(read, "running", args["ipAddressType"] != "ipv6")
            log(x["arn"], "created", x.get("publicIpAddress", "—"))
            server=Server(self.a, self.r, n, x["arn"])
            status = ""
            if policy:
                try:
                    with exclusive(x["arn"]):
                        server.read()
                        for rule in initial_rules(policy,args["ipAddressType"]):
                            require(self.a,3)
                            response=self.c.open_instance_public_ports(instanceName=n,portInfo=rule)
                            if response.get("operation",{}).get("status")=="Failed":
                                raise Notice("AWS rejected rule")
                            log(x["arn"],"open",rule_label(rule))
                    status = "درخواست فایروال ثبت شد."
                except Exception as err:
                    status = "⚠️ اعمال کامل فایروال تأیید نشد. قوانین فعال را بررسی کن.\n"+monitoring.report(err,is_owner())
            if n in passwords:
                try:
                    bot.edit_message_text(ssh_message(self.label,n,passwords[n],x),
                                          owner,receipts[n],parse_mode="HTML")
                except Exception:
                    status+="\nآدرس را از مشخصات سرور بردار. پیام رمز به‌روز نشد."
                render(server.label+" | بررسی ورود با رمز…",None)
                with exclusive(x["arn"]):
                    current=server.read()
                    outcome=ssh_setup.verify(self.c,current,passwords.pop(n),auth)
                status=(status+"\n"+outcome).strip()
            if "key" in generated and auth!="password" and is_owner():
                render(server.label+" | بررسی ورود با کلید…",None)
                status=(status+"\n"+ssh_setup.verify_key(self.c,server.read(),generated["key"])).strip()
            completed.append((server, x, status))
        if len(completed) == 1:
            server.show(status)
        else:
            menu("سرورهای ساخته‌شده\n\n"+"\n\n".join(
                f"{flag(srv.r)} {srv.n} • {data.get('publicIpAddress') or ', '.join(data.get('ipv6Addresses',[]))}\n"+" • ".join(hardware_lines(data))+("\n"+note if note else "")
                for srv,data,note in completed),
                [(flag(srv.r)+" "+srv.n,srv.show) for srv,_,_ in completed])


def execute(action):
    try:
        action()
    except Notice as e:
        menu(str(e))
    except Exception as e:
        code = monitoring.report(e,is_owner())
        menu("خطا: " + code + "\nقبل از تکرار، وضعیت منابع AWS را بررسی کن.")


def allowed(msg,user):
    return bool(msg and user and msg.chat.type=="private" and msg.chat.id==user.id)

def enter(uid):
    view.__dict__.clear()
    view.uid=uid
    view.grants=permissions(uid)
    return bool(view.grants)

def message(m):
    if not allowed(m,m.from_user):
        return
    uid=m.from_user.id
    if m.text.strip()=="/id":
        bot.send_message(uid,f"Telegram ID: <code>{uid}</code>",parse_mode="HTML")
        return
    try:
        if not enter(uid):
            return
        with lock:
            item=pending.pop(uid,None)
            if m.text.startswith("/"):
                invalidate(uid)
        if m.text.startswith("/") or not item or item[0]<time.monotonic() or item[4]!=view.grants:
            execute(home)
        else:
            view.message_id,view.trail=item[2:4]
            execute(P(item[1],m.text.strip()))
    finally:
        view.__dict__.clear()
        view.trail=()

def callback(q):
    if not allowed(q.message,q.from_user):
        return
    uid=q.from_user.id
    try:
        if not enter(uid):
            bot.answer_callback_query(q.id,"دسترسی ندارید.")
            return
        with lock:
            item=buttons.get(q.data)
            if item and item[2:]==(uid,view.grants) and item[0]>=time.monotonic():
                buttons.pop(q.data,None)
                if pending.get(uid,(0,None,None))[2]==getattr(q.message,"message_id",None):
                    pending.pop(uid,None)
                for row in q.message.reply_markup.keyboard:
                    for b in row:
                        other=buttons.get(b.callback_data)
                        if other and other[2]==uid:
                            buttons.pop(b.callback_data,None)
            else:
                item=None
        if not item:
            bot.answer_callback_query(q.id,"منقضی شد. /start")
            return
        bot.answer_callback_query(q.id)
        view.message_id=getattr(q.message,"message_id",None)
        execute(item[1])
    finally:
        view.__dict__.clear()
        view.trail=()


if __name__ == "__main__":
    os.umask(0o077)
    os.environ["AWS_SHARED_CREDENTIALS_FILE"] = str(
        Path("config/credentials").resolve()
    )
    os.environ["AWS_EC2_METADATA_DISABLED"] = "true"
    settings = configparser.ConfigParser(interpolation=None)
    settings.read("config/settings")
    accounts = dict(settings["accounts"])
    bot_identity = int(settings["bot"]["token"].split(":")[0])
    owner = settings.getint("bot", "owner")
    limit = settings.getint("bot", "limit")
    bot = telebot.TeleBot(settings["bot"]["token"], num_threads=8)
    telebot.logger.disabled = True
    bot.register_message_handler(message, content_types=["text"])
    bot.register_callback_query_handler(callback, func=lambda q: True)

    def notify(text):
        try:
            bot.send_message(owner, text)
        except Exception:
            return

    threading.Thread(
        target=extras.alerts, args=(accounts, client, usage, notify), daemon=True
    ).start()
    watch = monitoring.Watch(accounts,client,lambda msg: bot.send_message(owner,msg))
    threading.Thread(target=watch.run,daemon=True).start()
    bot.infinity_polling(
        skip_pending=True, allowed_updates=["message", "callback_query"]
    )
