# نصب آزمایشی HPR روی Ubuntu

این راهنما برای پیش‌نمایش `v1.1.0-rc.1` و Python 3.11 یا جدیدتر است.
API روی loopback اجرا می‌شود. ابزار اتصال به `sina1991/login` فعلاً ثبت
پروژه در فهرست را پوشش می‌دهد. نصب HTTPS و ورود مشترک در انتهای راهنما به‌صورت آزمایشی مستند شده است. نسخهٔ پایدار پایه `v1.0.0` است.

## ۱. دریافت نسخهٔ دقیق

با کاربر عادی سرور اجرا کنید. این فرمان‌ها برای یک پوشهٔ تازه به نام
`hpr-preview` هستند.

```bash
sudo apt-get update
sudo apt-get install -y git curl python3-venv

cd "$HOME"
git clone https://github.com/sina1991/hpr.git hpr-preview
cd hpr-preview
git checkout --detach 2f629049351f64971881ce8b8cbf18534e32ef96
git rev-parse HEAD

python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
```

## ۲. اجرای جمع‌آورنده

در ترمینال اول اجرا کنید. مسیر داده برای این آزمایش جداست. اگر Biquote
توکن لازم دارد، دو خط آخر قبل از اجرای جمع‌آورنده را فعال کنید و توکن را
در اعلان ترمینال وارد کنید.

```bash
cd "$HOME/hpr-preview"
umask 077
export HPR_DB_PATH="$HOME/.local/share/hpr-preview/xauusd.sqlite3"
install -d -m 0700 "$(dirname "$HPR_DB_PATH")"

# read -r -s -p 'Biquote token: ' HPR_BIQUOTE_TOKEN && printf '\n'
# export HPR_BIQUOTE_TOKEN

.venv/bin/python -m hpr collect
```

## ۳. اجرای API و بررسی سلامت

در ترمینال دوم اجرا کنید و آن را باز بگذارید.

```bash
cd "$HOME/hpr-preview"
export HPR_DB_PATH="$HOME/.local/share/hpr-preview/xauusd.sqlite3"
export HPR_API_HOST=127.0.0.1
export HPR_API_PORT=18080
.venv/bin/python -m hpr api
```

در ترمینال سوم روی همان سرور نتیجه را بررسی کنید.

```bash
curl -fsS http://127.0.0.1:18080/health
curl -fsS http://127.0.0.1:18080/api/v1/price
```

تا زمانی که اولین کندل ذخیره شود، مسیر قیمت می‌تواند HTTP 404 بدهد.
برای بررسی ارتباط با منبع داده، فیلدهای `collector_error` و `last_success`
در پاسخ سلامت را ببینید.

## ۴. آزمون ثبت HPR در فهرست ورود

این مرحله از یک فهرست موقت استفاده می‌کند و هیچ پنل یا سرویس ورود فعالی
روی سرور ایجاد نمی‌کند. URL نمونه فقط برای ثبت آزمایشی است.

```bash
cd "$HOME/hpr-preview"
test_dir=$(mktemp -d)
git clone https://github.com/sina1991/login.git "$test_dir/login"
git -C "$test_dir/login" checkout --detach bde0e32657686c3fb14fd32359ec065248cd02c0
python3 "$test_dir/login/registry.py" --db "$test_dir/projects.sqlite3" init
bash scripts/login-catalog.sh "$test_dir/projects.sqlite3" https://hpr.example.com
bash scripts/login-catalog.sh "$test_dir/projects.sqlite3" https://hpr.example.com
python3 "$test_dir/login/registry.py" --db "$test_dir/projects.sqlite3" list
```

انتظار می‌رود خروجی فقط یک رکورد با شناسهٔ `hpr` داشته باشد.

## توقف و بازگشت

جمع‌آورنده و API را در ترمینال‌های خود با `Ctrl+C` متوقف کنید. این اجرا
سرویس systemd، تنظیمات Nginx یا پورت عمومی ایجاد نمی‌کند. فایل SQLite
آزمایش در مسیر اختصاصی باقی می‌ماند. برای برگشت کد به نسخهٔ پایدار،
از داخل checkout آزمایشی دستور زیر را اجرا کنید.

```bash
git checkout --detach v1.0.0
```

## نصب ماندگار با systemd

ابتدا API دستی روی پورت 18080 را با Ctrl+C متوقف کنید. نصب ماندگار، نسخهٔ
checkout فعلی را در `/opt/hpr-data` و پایگاه جداگانه را در
`/var/lib/hpr-data/xauusd.sqlite3` قرار می‌دهد. پایگاه اجرای دستی
خودکار منتقل نمی‌شود. برای انتقال تاریخچه از رویهٔ snapshot و import
در README استفاده کنید.

پس از checkout شاخهٔ پیش‌نمایش، از ریشهٔ مخزن اجرا کنید.

```bash
sudo bash install.sh
systemctl is-enabled hpr-collector hpr-api
systemctl is-active hpr-collector hpr-api
curl -fsS http://127.0.0.1:18080/health
```

اگر Biquote به توکن نیاز دارد، با دستورهای زیر
مقدار `HPR_BIQUOTE_TOKEN` را وارد کنید. سپس دسترسی فایل را محدود کنید و
جمع‌آورنده را دوباره راه‌اندازی کنید.

```bash
sudo test -e /etc/hpr-data/collector.env || sudo install -m 0600 /dev/null /etc/hpr-data/collector.env
sudoedit /etc/hpr-data/collector.env
sudo chmod 0600 /etc/hpr-data/collector.env
sudo systemctl restart hpr-collector
sudo journalctl -u hpr-collector -u hpr-api -n 50 --no-pager
```

برای توقف و غیرفعال‌کردن شروع خودکار، بدون حذف پایگاه یا تنظیمات:

```bash
sudo systemctl disable --now hpr-api hpr-collector
```

## اتصال به ورود مشترک و باز کردن HPR در مرورگر

برای نصب تازه، از ریشهٔ checkout قابلیت ورود مشترک را فعال کنید.
ایمیل گواهی و ایمیل اپراتور اولیه را با مقادیر واقعی جایگزین کنید.

```bash
sudo bash install.sh --shared-login x.30na.top acme@example.org operator@example.org
```

اگر HPR قبلاً روی `127.0.0.1:18080` نصب شده و پاسخ می‌دهد، از checkout
جدید فقط اتصال‌دهنده را اجرا کنید. این فرمان نسخهٔ HPR فعال را تغییر
نمی‌دهد.

```bash
sudo bash scripts/install-login.sh x.30na.top acme@example.org operator@example.org
```

اتصال‌دهنده commit مشخص مخزن `sina1991/login` را دریافت و پیش از اجرا
SHA آن را مقایسه می‌کند. در صورت وجود نصب محلی login، همان دامنه و ایمیل
حساب اولیه را وارد کنید. DNS و TCP 80/443 باید از اینترنت به میزبان
برسند و دامنه نباید virtual host دیگری در Nginx داشته باشد.

پس از نصب، از مرورگر `https://x.30na.top/projects/` را باز کنید و
HPR را انتخاب کنید. راهنمای حساب اولیه، آزمون و توقف پنل در
[مستند نصب login](https://github.com/sina1991/login/blob/d379a5843710056e513a21eaab999ec8d3faa93c/docs/local-install-fa.md)
آمده است. بدون کوکی، درخواست به `/hpr/api/v1/price` باید HTTP 401 بدهد.

آزمون ورود کامل مرورگر، صدور گواهی واقعی و اجرای دوباره پس از reboot
هنوز روی محیط مجزای Ubuntu ثبت نشده‌اند.

### اتصال HPR فعال روی x.30na.top بدون ورودی

از ریشهٔ checkout جدید، برای افزودن ورود مشترک به HPR فعال اجرا کنید.

```bash
sudo bash scripts/install-login.sh
```

دامنهٔ پیش‌فرض این فرمان `x.30na.top` است. برای میزبان دیگر دامنه را به
عنوان تنها آرگومان بدهید. حساب اولیه محلی است و به صندوق ایمیل نیاز
ندارد. اطلاعات اولیه در `/etc/30na-login/local/initial-account` است.

### رفع خطای 500 پس از ورود

اگر لاگ Keycloak برای `USER_INFO_REQUEST_ERROR` پیام `Missing token`
دارد، نسخهٔ اصلاح‌شدهٔ این شاخه را checkout و `sudo bash
scripts/install-login.sh` را دوباره اجرا کنید. این اجرا تنظیمات Nginx
را بازسازی می‌کند و پایگاه Keycloak و حساب موجود را حفظ می‌کند.

## اتصال داشبورد کامل HPR و بک‌تست

داشبورد تحقیقاتی از commit
`36fb54f020a5c2d2a5d702d5adafe8d0eec71ca3` شاخهٔ `fix/replay-ledger`
اجرا می‌شود. در یک checkout جدا اجرا کنید تا نسخهٔ جمع‌آورنده تغییر
نکند. مقدار HPR_DB_PATH باید به فایل تاریخچهٔ موجود اشاره کند.

```bash
cd "$HOME"
git clone https://github.com/sina1991/hpr.git hpr-research
cd hpr-research
git checkout --detach 36fb54f020a5c2d2a5d702d5adafe8d0eec71ca3
export HPR_DB_PATH="$HOME/.local/share/hpr-preview/xauusd.sqlite3"
test -f "$HPR_DB_PATH" &&
  "$HOME/hpr-preview/.venv/bin/python" -m hpr dashboard --port 8766
```

این ترمینال را باز نگه دارید. از checkout نصب‌کننده در ترمینال دیگر:

```bash
curl -fsS http://127.0.0.1:8766/research/status &&
  sudo bash scripts/install-login.sh --research
```

از پنل پروژه‌ها کارت HPR را باز کنید. فعال‌سازی این گزینه برای میزبان
در تنظیمات نصب نگهداری می‌شود. این راه‌اندازی داشبورد به صورت دستی
است و کنترل‌های بک‌تست روی تاریخچهٔ انتخاب‌شده کار می‌کنند.

### اجرای دائمی داشبورد بک‌تست با systemd

در ترمینال داشبورد دستی، Ctrl+C بزنید تا پورت 8766 آزاد شود. از checkout
جدید HPR اجرا کنید:

```bash
sudo bash scripts/install-research-service.sh
systemctl is-enabled hpr-research
systemctl is-active hpr-research
curl -fsS http://127.0.0.1:8766/research/status
```

مسیر پیش‌فرض داده همان مسیر اجرای دستی است. اگر داشبورد دستی با یک
تاریخچهٔ دیگر اجرا شده است، مسیر مطلق همان فایل را به عنوان آرگومان
به نصب‌کننده بدهید. اجرای سرویس فایل SQLite را جایگزین نمی‌کند.
برای توقف موقت از `sudo systemctl stop hpr-research` استفاده کنید.
پس از موفقیت آزمون سلامت می‌توانید ترمینال SSH را ببندید.

برای کارکرد Replay با سرویس، ابتدا نسخهٔ داشبورد را طبق کامیت بالا
به‌روز کنید و سپس نصب‌کنندهٔ سرویس را اجرا کنید. systemd دفتر ثبت Replay
را در مسیر `/var/lib/hpr-research/replay-ledger.sqlite3` نگه می‌دارد.
اگر دفتر ثبت قبلی کنار فایل داده وجود دارد، فایل در مسیر قبلی باقی می‌ماند
و سرویس دفتر ثبت جدیدی در مسیر خودش ایجاد می‌کند.

### ارتقای Collector برای ثبت نمونه‌های ۱۰ثانیه‌ای

از checkout نسخهٔ جدید، SHA نسخهٔ فعال را از مسیر نصب بخوانید و
ارتقا را با همان SHA اجرا کنید. فایل تنظیمات و دیتابیس نصب قبلی حفظ
می‌شوند. این عملیات Collector و API را راه‌اندازی مجدد می‌کند.

```bash
active_release=$(readlink -f /opt/hpr-data/current)
sudo bash install.sh --upgrade-from "${active_release##*/}"
```

برای استفاده از تاریخچهٔ موجود داشبورد در دیتابیس Collector، ابتدا
با `python -m hpr import-history --source PATH --dry-run` منبع را
اعتبارسنجی کنید. با تنظیم `HPR_DB_PATH` روی فایل Collector و اجرای
همین فرمان بدون `--dry-run`، کندل‌های بستهٔ منبع وارد می‌شوند و
کندل‌های بستهٔ موجود مقصد اولویت دارند. فایل منبع فقط خوانده می‌شود.

سپس از checkout نسخهٔ اصلاح سرویس تحقیق، نصب‌کنندهٔ
`scripts/install-research-service.sh` را با مسیر مطلق فایل Collector
اجرا کنید. `/research/status` باید تاریخچهٔ ادغام‌شده را نشان دهد.
`/research/samples` پس از دریافت کندل باز و تازه تعداد نمونه‌ها را
نشان می‌دهد. دادهٔ واردشدهٔ M1 نمونهٔ ۱۰ثانیه‌ای تولید نمی‌کند.
