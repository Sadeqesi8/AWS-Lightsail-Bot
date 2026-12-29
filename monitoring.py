import json
import os
import re
import threading
import time
from pathlib import Path
from datetime import datetime, timezone

def stamp(t):
    return datetime.fromtimestamp(t, timezone.utc).strftime('%Y-%m-%d %H:%M UTC')

class Traced:
    def __init__(self, raw, alias, region, service):
        self.raw, self.context = raw, (alias, region, service)

    def __getattr__(self, name):
        method = getattr(self.raw, name)
        if name.startswith('_') or not callable(method):
            return method
        def invoke(*args, **kwargs):
            try:
                return method(*args, **kwargs)
            except Exception as exc:
                exc.aws_context = (*self.context, ''.join(p.title() for p in name.split('_')))
                raise
        return invoke

def report(exc, private=True):
    a,r,s,op = getattr(exc,'aws_context',('—','—','AWS','—'))
    response = getattr(exc,'response',{}) or {}
    err = response.get('Error',{})
    code = str(err.get('Code') or type(exc).__name__)
    op = getattr(exc,'operation_name',None) or op
    if not hasattr(exc,'aws_context') and not err:
        return code
    lines = [code, f'{a} | {r} | {s}:{op}']
    if 'service control policy' in str(err.get('Message','')).lower():
        lines.append('محدودیت سازمانی AWS (SCP) برای این درخواست.')
    elif 'Denied' in code or 'Unauthorized' in code:
        lines.append('دسترسی رد شد. مجوز عملیات و محدودیت ریجن را بررسی کن.')
    elif code in ('InvalidClientTokenId','UnrecognizedClientException','ExpiredToken','SignatureDoesNotMatch','NoCredentialsError','InvalidAccessKeyId'):
        lines.append('اعتبار کلید، توکن و ساعت سرور را بررسی کن.')
    elif 'Timeout' in code or 'Connection' in code:
        lines.append('ارتباط با AWS برقرار نشد. وضعیت کلید مشخص نیست.')
    elif code=='AccountMismatch':
        lines.append('شناسه حساب با پروفایل ثبت‌شده مطابقت ندارد.')
    elif 'Throttl' in code:
        lines.append('تعداد درخواست‌ها بیش از حد مجاز است.')
    if private:
        msg = ' '.join(str(err.get('Message','')).split())
        if re.search(r'(?i)password|private.key|secret|token[=: ]|user.?data|authorization:|credential=|signature[=:]|-----BEGIN',msg):
            msg = ''
        msg = re.sub(r'(?:AKIA|ASIA)[A-Z0-9]{16}|[a-zA-Z0-9+/=_-]{36,}', '[hidden]',msg)
        if msg:
            lines.append(msg[:650])
        rid = response.get('ResponseMetadata',{}).get('RequestId')
        if rid:
            lines.append('Request ID: '+str(rid)[:100])
    return '\n'.join(lines)

def probe(client,a,expected):
    try:
        if str(client(a,service='sts').get_caller_identity()['Account']) != str(expected):
            e = ValueError()
            e.aws_context = (a,'us-east-1','sts','GetCallerIdentity')
            e.response = {'Error':{'Code':'AccountMismatch'}}
            raise e
        client(a).get_regions()
    except Exception as e:
        return report(e)
    return ''

class Watch:
    def __init__(self, accounts, client, send, path=Path('data/api-health.json')):
        self.accounts,self.client,self.send,self.path = accounts,client,send,path
        self.lock = threading.Lock()
        try:
            saved=json.loads(path.read_text())
        except (OSError,ValueError):
            saved={}
        self.rows={a:d for a,d in saved.items() if isinstance(d,dict) and a in accounts and d.get('id')==accounts[a]} if isinstance(saved,dict) else {}

    def detail(self,a):
        with self.lock:
            d=self.rows.get(a,{})
        if not d:
            return '⏳ '+a+' | در انتظار بررسی'
        n=d['count']
        return ('🔴' if n>=3 else '🟠' if n else '🟢')+' '+a+' | '+stamp(d['at'])+'\n'+(
            f'خطاهای متوالی: {n}\n'+d['error'] if n else 'STS و GetRegions موفق')

    def check(self,a):
        error=probe(self.client,a,self.accounts[a])
        now=int(time.time())
        prev=self.rows.get(a,{})
        n=prev.get('count',0)+1 if error else 0
        start=prev['start'] if prev.get('count') or prev.get('sent') else now
        sent=prev.get('sent',False)
        message=''
        if n>=3 and not sent:
            message=f'🔴 اختلال API | {a} | {self.accounts[a]}\n{stamp(now)} | {n} خطای متوالی\n{error}'
        elif not n and sent:
            message=f'🟢 اتصال API برقرار شد | {a}\n{stamp(now)}\nاز اولین خطا حدود {max(0,now-start)//60} دقیقه'
        if message:
            try:
                self.send(message)
                sent=bool(n)
            except Exception:
                pass
        with self.lock:
            self.rows[a]=dict(id=self.accounts[a],count=n,error=error,at=now,start=start,sent=sent)
            tmp=self.path.with_suffix('.tmp')
            tmp.write_text(json.dumps(self.rows))
            os.replace(tmp,self.path)

    def run(self):
        while True:
            tick=time.monotonic()
            for a in self.accounts:
                try:
                    self.check(a)
                except Exception as e:
                    print('Monitor:',a,type(e).__name__,flush=True)
            time.sleep(max(1,300-(time.monotonic()-tick)))
