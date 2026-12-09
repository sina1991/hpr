# نصب آزمایشی HPR روی Ubuntu

این راهنما برای پیش‌نمایش `v1.1.0-rc.1` و Python 3.11 یا جدیدتر است.
API روی loopback اجرا می‌شود. ابزار اتصال به `sina1991/login` فعلاً ثبت
پروژه در فهرست را پوشش می‌دهد. سرویس OIDC، پنل ورود و استقرار عمومی HTTPS
هنوز آمادهٔ تحویل نیستند. نسخهٔ پایدار پایه `v1.0.0` است.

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
