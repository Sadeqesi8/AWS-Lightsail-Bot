<p align="center">
  <img src="assets/logo.webp" width="112" alt="AWS Lightsail Bot logo">
</p>

<h1 align="center">AWS Lightsail Bot</h1>

<p align="center">
  <a href="#fa">فارسی</a> · <a href="#en">English</a> · <a href="GUIDE.fa.md">راهنمای نصب و مدیریت</a>
</p>

<p align="center">
  <img src="assets/banner.webp" width="860" alt="مدیریت حساب AWS Lightsail در تلگرام با استفاده از API">
</p>

<a id="fa"></a>

<div dir="rtl">

## مدیریت AWS Lightsail در تلگرام

با این ربات می‌توانید از داخل یک گفت‌وگوی خصوصی تلگرام، سرورهای لینوکسی چند حساب AWS Lightsail را مدیریت کنید. برای هر حساب یک نام دلخواه انتخاب کنید، سرورهای روشن و خاموش را ببینید و با انتخاب نام هر سرور به مشخصات و ابزارهای مدیریت آن برسید. ربات روی میزبان خودتان اجرا می‌شود و از طریق API به AWS وصل می‌شود.

### امکانات

- **حساب‌ها و مدیران** — برای هر مدیر مشخص کنید به کدام حساب‌ها دسترسی دارد و چه عملیاتی می‌تواند انجام دهد.
- **ساخت سرور** — ریجن، ناحیهٔ دسترسی، سیستم‌عامل، پلن و نوع شبکه را انتخاب کنید. برای ساخت مجدد با تنظیمات مشابه، قالب ذخیره کنید.
- **مدیریت سرور** — سرور را روشن، خاموش، ری‌استارت یا حذف کنید، اسنپ‌شات بگیرید و مشخصات پردازنده، حافظه، دیسک و آدرس‌های IP را ببینید.
- **شبکه و فایروال** — قوانین ورودی IPv4 و IPv6 را مدیریت کنید. برای تغییر IP عمومی پویا، ربات سرور را متوقف و دوباره روشن می‌کند. این کار اتصال را موقتاً قطع می‌کند.
- **ورود با کلید SSH** — کلید جدید بسازید یا کلید موجود را انتخاب کنید. ربات فایل خصوصی کلید جدید را فقط برای مالک می‌فرستد و رمز ورود تولید نمی‌کند.
- **پایش و هشدار** — وضعیت API هر حساب هر پنج دقیقه بررسی می‌شود. پس از سه خطای متوالی و هنگام برقراری مجدد ارتباط، مالک پیام دریافت می‌کند.
- **هزینه و سهمیه** — هزینهٔ ماه جاری حساب تا پایان روز قبل را ببینید و هشدار بودجه تنظیم کنید. بخش سهمیه، مقادیر پیش‌فرض و اعمال‌شدهٔ vCPU در EC2 را جدا از ظرفیت Lightsail نمایش می‌دهد.

### نصب با یک دستور

روی سرور Ubuntu یا Debian در ترمینال Bash با کاربر root و با دسترسی به curl و tar اجرا کنید. نصب‌کننده کد را در پوشهٔ <code>~/lightsail</code> قرار می‌دهد. برای نصب موجود، همان دستور را با کاربر نصب اجرا کنید. برای به‌روزرسانی‌های بعدی گزینهٔ ۱۵ منوی <code>awsbot</code> را انتخاب کنید. هنگام به‌روزرسانی، ربات برای مدت کوتاهی از دسترس خارج می‌شود.

</div>

```bash
bash <(curl -fsSL https://raw.githubusercontent.com/Sadeqesi8/AWS-Lightsail-Bot/main/bootstrap.sh)
```

<div dir="rtl">

توکن ربات، شناسهٔ عددی مالک و اطلاعات AWS را فقط در ترمینال وارد کنید. بعد از نصب، در تلگرام <code>/start</code> و برای مدیریت روی سرور <code>awsbot</code> را اجرا کنید.

[راهنمای کامل نصب، تنظیم دسترسی‌ها و مدیریت ربات](GUIDE.fa.md) · [نمونهٔ مجوزهای IAM](iam.json)

**حریم خصوصی** — کلیدهای خصوصی جدید بدون رمز فایل ارسال می‌شوند. اطلاعات ورود را در جای امن نگه دارید و پوشه‌های تنظیمات و داده‌ها را در گیت‌هاب منتشر نکنید.

</div>

---

<a id="en"></a>

## Manage AWS Lightsail from Telegram

Run this bot on your own host to manage Linux instances across multiple AWS Lightsail accounts through the AWS API. Give each account a short name, open it in a private Telegram chat, and select an instance to view its details or manage it. The bot interface is in Persian.

### Features

- **Accounts and permissions** — Choose which accounts each Telegram administrator can access and which actions they can perform.
- **Instance creation** — Select a region, Availability Zone, OS image, plan and network type. Save common settings as reusable launch templates.
- **Server management** — Start, stop, reboot or delete instances, create snapshots and inspect CPU, memory, storage and IP addresses.
- **Networking** — Manage inbound IPv4 and IPv6 rules. Refresh a dynamic public IP with a stop and start cycle that briefly interrupts connectivity.
- **SSH keys** — Create a new key pair or select an existing one. Only the owner receives the new private key file. The bot does not generate login passwords.
- **Monitoring** — Check API access every five minutes. Notify the owner after three consecutive failures and again when access recovers.
- **Costs and quotas** — View account spending through yesterday, configure budget alerts and compare default and applied EC2 vCPU quotas. EC2 quotas do not indicate available Lightsail capacity.

### One-command installation

Run this in an interactive Bash terminal as root on Ubuntu or Debian with curl and tar installed. The [installer](bootstrap.sh) downloads the main branch into `~/lightsail` and updates an existing installation there. Run as the original installer account. Future updates are available through option 15 in `awsbot`. Updates briefly restart the bot. Review the [sample IAM policy](iam.json) and prepare your bot token, numeric owner ID and IAM credentials.

```bash
bash <(curl -fsSL https://raw.githubusercontent.com/Sadeqesi8/AWS-Lightsail-Bot/main/bootstrap.sh)
```

Follow the prompts, send `/start` in a private chat with the bot and run `awsbot` on the host to manage accounts. See the [Persian operations guide](GUIDE.fa.md) for configuration and troubleshooting.

**Credential handling** — New private key files have no passphrase. Store credentials securely and keep `config/`, `data/` and private keys out of Git.

## انتقال حساب‌های AWS | Account migration

در منوی `awsbot` با گزینهٔ **۱۶** از حساب‌ها بکاپ رمزدار بگیرید. فایل را به میزبان جدید منتقل کنید و در نصب اولیه به‌جای نام حساب `/restore` را وارد کنید. برای ربات نصب‌شده گزینهٔ **۱۷** را بزنید. [راهنمای انتقال](GUIDE.fa.md#انتقال-حسابها)

Use **16** in the host menu to encrypt AWS profiles with a new passphrase (12+ characters). Transfer the resulting file from `~/awsbot-backups/` over SSH. Enter `/restore` at the profile alias prompt during setup, or choose **17** on an existing installation. Enter the file path and password, review the profiles and type `RESTORE`. Existing aliases and account IDs are skipped. All new identities must pass AWS STS verification before saving. A running bot restarts.

Only AWS aliases, account IDs, API keys and optional session tokens are included. Keep the passphrase separate. Telegram settings, admins, databases and SSH keys stay on their original host.

---

<p align="center" dir="rtl">این پروژه به‌طور کامل با <b dir="ltr">ChatGPT astr6.3</b> توسعه داده شده است.</p>
<p align="center">This project was developed entirely with <b>ChatGPT astr6.3</b>.</p>
