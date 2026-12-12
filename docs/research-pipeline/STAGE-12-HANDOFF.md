# مرحله ۱۲ — Integration / Projects

## دو checkout

- HPR، شاخه `feat/hpr-research-pipeline`. هر ده داشبورد از فاز ۲ تا ۱۱ ثبت شده‌اند.
- درگاه Login، شاخه `feat/hpr-workflow-projects`. کارت Historical Data، لینک ورودی Research Pipeline و ده لینک ترتیبی را زیر همان مسیر منتشر می‌کند. لینک همراه با Job ID داخل خود HPR ایجاد می‌شود تا شناسهٔ خصوصی در Projects عمومیِ نشست نمایش داده نشود.
- مسیر عملیاتی `/hpr-historical-data/research-pipeline/` از reverse proxy موجود به سرویس loopback پورت 8769 می‌رسد. OAuth2 Proxy حساب تأییدشده را برای HPR تعیین می‌کند. کلاینت عمومی نباید مستقیم به پورت 8769 دسترسی داشته باشد. بررسی loopback با حساب مصنوعی فقط برای آزمون محلی سرویس است.
- نصب‌کننده پس از آمادگی Historical Data، ترتیب رجیستری و دسترسی صفحه، API، JS و تمام داشبوردها را با `scripts/verify-hpr-research-pipeline.py` کنترل می‌کند. بدون هدر حساب، چهار مسیر اصلی باید 401 باشند.

## پیش از ارتقا

۱. SHA فعلی هر checkout را ذخیره کنید. از تمیز بودن هر دو checkout و آماده بودن شاخه‌های نصب‌شده برای fast-forward مطمئن شوید.
۲. عملیات فعال پژوهش و دریافت داده را بررسی کنید. برای تهیهٔ پشتیبان با downtime هماهنگ‌شده، ابتدا سرویس را متوقف کنید.
۳. از **کل** StateDirectory واقعی، با مالکیت و مجوزها، پشتیبان سازگار بگیرید. SQLite رجیستری، cache، Snapshot، گزارش و دفتر معاملات همراه هم بازیابی می‌شوند. مسیر واقعی روی systemd ممکن است زیر `/var/lib/private/` باشد. پشتیبان را خارج از StateDirectory در مسیر خصوصی ذخیره و با `tar -tf` بررسی کنید. فقط کپی فایل SQLite برای بازیابی کافی نیست.
۴. صفحه و پیکربندی فعلی درگاه را پشتیبان بگیرید. برای سایت دارای HPR ثبت‌شده، فرمان refresh خودش قبل از تغییر صفحه نسخهٔ پشتیبان خصوصی می‌گیرد.

## ارتقای HPR

در checkout نصب‌شده و با دسترسی root اجرا شود. فرمان merge در واگرایی شاخه متوقف می‌شود.

```bash
clear
cd /opt/hpr-historical-data &&
git fetch origin feat/hpr-research-pipeline &&
git switch feat/hpr-research-pipeline &&
git merge --ff-only origin/feat/hpr-research-pipeline &&
bash scripts/install-hpr-historical-data.sh
```

```bash
clear
cd /opt/hpr-historical-data
git log -1 --oneline
systemctl status hpr-historical-data.service --no-pager
PYTHONPATH="$PWD" .venv/bin/python scripts/verify-hpr-research-pipeline.py
```

## به‌روزرسانی Projects

اگر پروژه قبلاً در درگاه نصب شده و مسیر آن هم‌اکنون کار می‌کند، checkout درگاه را در شاخهٔ `feat/hpr-workflow-projects` به‌روز کنید. مسیر نمونه را با checkout واقعی جایگزین کنید.

```bash
clear
cd /opt/hpr-historical-login &&
git fetch origin feat/hpr-workflow-projects &&
git switch feat/hpr-workflow-projects &&
git merge --ff-only origin/feat/hpr-workflow-projects &&
sudo bash scripts/refresh-hpr-projects.sh
```

اگر پروژه یا مسیر reverse proxy هنوز وجود ندارد، ابتدا راهنمای ثبت درگاه [Historical Data](../hpr-historical-data-fa.md) را اجرا کنید. refresh برای درگاه دارای مسیر محافظت‌شده طراحی شده است.

## پذیرش عملیاتی و بازگشت

- در نشست خصوصی، Projects و یکی از مسیرهای مستقیم مراحل را بدون ورود بررسی کنید. Projects باید به ورود هدایت شود و API پژوهش باید 401 بدهد. با نشست معتبر هر ده لینک، بازگشت به Projects و بازکردن یک Job موجود را بررسی کنید.
- با حساب آزمایشی دوم، بازنشدن Job حساب اول و جدا بودن فهرست Jobها را بررسی کنید. یک گزارش موجود را باز کنید و صادرات JSON/CSV را بررسی کنید.
- در خطای صفحهٔ Projects، فایل پشتیبان چاپ‌شده توسط refresh را با mode 0644 از طریق فایل موقت هم‌پوشهٔ `projects.html` به نام اصلی برگردانید. فقط اگر پیکربندی Nginx نیز تغییر کرده، همان نسخهٔ پشتیبان را بازیابی، `nginx -t` و reload کنید.
- برای بازگشت سرویس، ابتدا سرویس را متوقف کنید و از وضعیت فعلی هم archive بگیرید. checkout را به SHA ثبت‌شدهٔ قبل از ارتقا برگردانید و نصب‌کنندهٔ همان نسخه را اجرا کنید. برای ناسازگاری داده، کل archive پیش از ارتقا را در حالت توقف سرویس با مجوز و مالکیت اصلی بازیابی کنید. بازیابی قدیمی، دادهٔ بعد از زمان پشتیبان را به نسخهٔ خودکار جایگزین نمی‌کند. پس از شروع، دوباره Job، گزارش و ورود را کنترل کنید.

## دامنهٔ آزمون تحویل

آزمون محلی شامل رندر Projects با رجیستری آزمایشی، انطباق ترتیب و مسیرها با HPR، HTTP loopback و prefixed، آزمون Chromium تا Final Report و پوشش تست‌های قبلی است. احراز هویت واقعی Keycloak/OAuth2 Proxy و نصب روی VPS نیازمند دسترسی به محیط عملیاتی‌اند.

- HPR: 423 passed, 1 skipped. Login: 14 passed.
- آزمون Chromium با صفحهٔ Projects تولیدشده، کنترل محافظت HTTP ده داشبورد و مسیر پژوهش تا Final Report موفق بود.
- آزمون کنترل‌های چارت، syntax نصب‌کننده و refresh، و git diff --check موفق بودند.
