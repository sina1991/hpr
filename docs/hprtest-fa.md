# نصب، به‌روزرسانی و عیب‌یابی HPR Test

HPR Test روی `127.0.0.1:8767` اجرا می‌شود و درگاه ورود مشترک آن را در مسیر `/hprtest/` ارائه می‌کند. چارت زنده از پایگاه Collector فقط خواندن انجام می‌دهد. نصب اول از SQLite Collector در `/var/lib/hpr-data/xauusd.sqlite3` یک کپی مستقل برای Replay و Backtest می‌سازد. نصب مجدد کپی موجود را حفظ می‌کند.

## نصب اولیه

روی Ubuntu 24.04 دارای systemd، با حساب root اجرا کنید. Collector باید دادهٔ اولیه را ساخته باشد.

```bash
git clone --branch hprtest --single-branch https://github.com/sina1991/hpr.git /root/hprtest &&
bash /root/hprtest/scripts/install-hprtest.sh
```

## به‌روزرسانی سرویس نصب‌شده

```bash
git -C /root/hprtest switch hprtest &&
git -C /root/hprtest pull --ff-only origin hprtest &&
bash /root/hprtest/scripts/install-hprtest.sh &&
systemctl is-active hprtest.service
```

نصب‌کننده واحد systemd را نیز به‌روزرسانی می‌کند. واحد جدید برای تنظیمات استراتژی هویت حساب را لازم می‌داند.

## به‌روزرسانی درگاه ورود مشترک

HPR Test و HPR Research باید پیش از اجرای نصب‌کنندهٔ درگاه در دسترس باشند. این نمونه برای درگاه موجود روی `x.30na.top` است و ایمیل اپراتور همان نصب را استفاده می‌کند.

```bash
hprtest_login_dir=$(mktemp -d) &&
hprtest_login_operator=$(sed -n 's/^operator=//p' /etc/30na-login/local/installation) &&
test -n "$hprtest_login_operator" &&
git clone --branch feat/hpr-eurousd-project --single-branch \
  https://github.com/sina1991/login.git "$hprtest_login_dir" &&
git -C "$hprtest_login_dir" switch --detach 9e85b159d20527c82df6f926e4f5815b399eadc4 &&
bash "$hprtest_login_dir/install.sh" x.30na.top "" "$hprtest_login_operator" --hprtest
```

## داده و تنظیمات

| مسیر | محتوا |
| --- | --- |
| `/var/lib/hpr-data/xauusd.sqlite3` | دیتابیس زندهٔ Collector |
| `/var/lib/hprtest/xauusd.sqlite3` | دادهٔ عملیاتی Replay و Backtest در HPR Test |
| `/var/lib/hprtest/replay-ledger.sqlite3` | دفتر ثبت Replay |
| `/var/lib/hprtest/chart-preferences.sqlite3` | تنظیمات ظاهر، تب و انتخاب‌ها، بازه، منبع و سرعت Replay به تفکیک حساب |
| `/var/lib/hprtest/strategy-settings/<account-hash>/<strategy>.json` | تنظیمات ذخیره‌شدهٔ هر استراتژی برای هر حساب |

اگر از نسخهٔ مشترک قدیمی ارتقا می‌دهید، JSONهای قدیمی در پوشه باقی می‌مانند. حساب‌های واردشده با پیش‌فرض استراتژی شروع می‌کنند و می‌توانند فایل متعلق به خود را در تب استراتژی بارگذاری، پیش‌نمایش و ذخیره کنند. خروجی JSON قبل از تغییرات مهم، راه بازیابی تنظیمات هر استراتژی است.

## بررسی پس از نصب

```bash
git -C /root/hprtest log -1 --oneline
systemctl is-active hprtest.service
curl -fsS http://127.0.0.1:8767/research/status
```

در [داشبورد آزمایشی](https://x.30na.top/hprtest/) با دو حساب وارد شوید. نام حساب را در سربرگ ببینید و مقدار متفاوتی را برای سرعت Replay و یک پارامتر استراتژی ذخیره کنید. پس از بارگذاری مجدد، همان مقادیر را برای هر حساب بررسی کنید. اگر هویت یا تنظیمات در دسترس نیستند، نسخهٔ درگاه را بررسی کنید. اگر داده نمی‌رسد یا Replay شروع نمی‌شود، وضعیت SQLite و گزارش سرویس را بررسی کنید.

```bash
journalctl -u hprtest.service -b -n 60 --no-pager
nginx -t
```

انتشار نسخهٔ ۳ از [PR شمارهٔ ۵](https://github.com/sina1991/hpr/pull/5) پیگیری می‌شود. نصب روی HPR Test برای تأیید رفتار پیش از ادغام و انتشار است.

## راهنمای کندلی همهٔ استراتژی‌ها

راهنمای کامل از مسیر `/hprtest/research/strategy-guides` و از داخل
داشبورد در دسترس است. راهنما تصاویر استراتژی‌های قبلی و کاتالوگ جدید را
در یک صفحه با جست‌وجو و انتخاب خانواده جمع می‌کند. برای افزودن کارت
«راهنمای کندلی HPR» در `/projects/`، پس از به‌روزرسانی HPR Test،
اسکریپت `scripts/install-strategy-guide-card.sh` را از شاخهٔ مربوط
در مخزن login روی سرور اجرا کنید. این اسکریپت تنها HTML صفحهٔ پروژه‌ها
را از رجیستری موجود دوباره می‌سازد و مسیر فعلی HPR Test را استفاده می‌کند.
