# نصب داشبورد مشترک HPR نسخهٔ ۳ روی Gold و EUR/USD

هر دو بازار از چارت، استراتژی‌ها، Replay و تنظیمات کاربران در مبنای HPR Test نسخهٔ ۳ استفاده می‌کنند. سرویس‌ها، SQLite، دفتر Replay و محل تنظیمات هر بازار مستقل‌اند. این راهنما روی Ubuntu 24.04 و systemd با حساب root اجرا می‌شود.

| بازار | شاخه | داشبورد لوپ‌بک | آدرس درگاه |
| --- | --- | --- | --- |
| Gold/USD | `main` | `127.0.0.1:8766` | `/hpr/` |
| EUR/USD | `hpr-eurousd` | `127.0.0.1:8768` | `/hpr-eurousd/` |

## ۱. HPR Gold

وابستگی‌های نصب را آماده کنید.

```bash
apt-get update && apt-get install -y git curl ca-certificates python3-venv
```

کد داشبورد را در مسیر زیر بگیرید. اگر همین checkout از قبل وجود دارد، از به‌روزرسانی سریع Git استفاده کنید.

```bash
if [[ -d /opt/hpr-gold/.git ]]; then
    git -C /opt/hpr-gold switch main &&
    git -C /opt/hpr-gold pull --ff-only origin main
else
    git clone --single-branch --branch main https://github.com/sina1991/hpr.git /opt/hpr-gold
fi
```

در نصب تازه، Collector و API طلا را پیش از داشبورد نصب کنید. در نصب موجود که API پورت ۱۸۰۸۰ سالم است، این گام لازم نیست.

```bash
bash /opt/hpr-gold/install.sh
```

```bash
bash /opt/hpr-gold/scripts/install-research-service.sh &&
systemctl is-active hpr-research.service &&
curl -fsS http://127.0.0.1:8766/research/status
```

نصب‌کننده مسیر پایگاه پژوهشی و حساب واحد مدیریت‌شدهٔ موجود را حفظ می‌کند. در نصب تازه، مسیر پیش‌فرض Collector در `/var/lib/hpr-data/xauusd.sqlite3` است، مگر اینکه SQLite قبلی در مسیر تاریخی پژوهش وجود داشته باشد. برای SQLite پژوهشی در مسیر دیگر، مسیر تأییدشدهٔ فایل خود را به عنوان تنها آرگومان نصب‌کننده بدهید. واحد با پیکربندی دستی باید پیش از نصب جداگانه بررسی شود.

## ۲. HPR EUR/USD

```bash
if [[ -d /opt/hpr-eurousd/.git ]]; then
    git -C /opt/hpr-eurousd switch hpr-eurousd &&
    git -C /opt/hpr-eurousd pull --ff-only origin hpr-eurousd
else
    git clone --single-branch --branch hpr-eurousd https://github.com/sina1991/hpr.git /opt/hpr-eurousd
fi
```

```bash
bash /opt/hpr-eurousd/scripts/install-eurousd.sh &&
systemctl is-active hpr-eurousd@collect.service hpr-eurousd@api.service hpr-eurousd@dashboard.service &&
curl -fsS http://127.0.0.1:8768/research/status
```

نصب‌کننده از `/var/lib/hpr-eurousd/eurusd.sqlite3` استفاده می‌کند و پیش‌فرض pip برای EUR/USD برابر `0.0001` است. در اجرای دستی CLI از همین کد مشترک، `HPR_SYMBOL=EURUSD` و مسیر SQLite را صریح تنظیم کنید. API قیمت EUR/USD در پورت ۱۸۰۸۱ و API طلا در پورت ۱۸۰۸۰ باقی می‌مانند.

## ۳. درگاه ورود و ثبت پروژه‌ها

این دستور برای `x.30na.top` است. اپراتور موجود از پیکربندی خوانده می‌شود و برای نصب تازه، پیش‌فرض درگاه `operator@x.30na.top` است. ابتدا حالت Gold Research را فعال کنید تا نصب اولیهٔ درگاه نیز پشتیبانی شود.

```bash
hpr_gateway_checkout=$(mktemp -d)
hpr_gateway_operator=operator@x.30na.top
if [[ -r /etc/30na-login/local/installation ]]; then
    hpr_gateway_operator=$(sed -n 's/^operator=//p' /etc/30na-login/local/installation)
fi
test -n "$hpr_gateway_operator" &&
git clone --single-branch --branch feat/hpr-eurousd-project \
  https://github.com/sina1991/login.git "$hpr_gateway_checkout" &&
git -C "$hpr_gateway_checkout" switch --detach 9e85b159d20527c82df6f926e4f5815b399eadc4 &&
bash "$hpr_gateway_checkout/install.sh" x.30na.top "" "$hpr_gateway_operator" --hpr-research &&
bash "$hpr_gateway_checkout/install.sh" x.30na.top "" "$hpr_gateway_operator" --hpr-eurousd
```

برای افزودن HPR Test در نصب تازه، [دستور نصب HPR Test](hprtest-fa.md) را اجرا کنید. درگاه فهرست پروژه‌های موجود را از کاتالوگ محلی بازسازی می‌کند.

## ۴. تأیید نصب

```bash
git -C /opt/hpr-gold log -1 --oneline
git -C /opt/hpr-eurousd log -1 --oneline
curl -fsS http://127.0.0.1:8766/research/status
curl -fsS http://127.0.0.1:8768/research/status
nginx -t
```

پس از ورود به [Gold](https://x.30na.top/hpr/) و [EUR/USD](https://x.30na.top/hpr-eurousd/)، نام حساب و نماد هر بازار را در سربرگ کنترل کنید. اگر در نصب تازه هنوز کندل ندارید، وضعیت Collector و سلامت API را بررسی کنید. برای بررسی جداسازی، سرعت Replay یا یک پارامتر استراتژی را فقط در یک بازار تغییر دهید و بازار دیگر را دوباره بارگذاری کنید.
