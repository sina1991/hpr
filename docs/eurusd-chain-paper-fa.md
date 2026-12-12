# نصب HPR Test EURUSD

از شاخهٔ آزمایشی `feat/eurusd-chain-paper` در مخزن‌های HPR و login استفاده کنید. این اسلات روی `127.0.0.1:8779` و پشت درگاه در `/hpr-eurusd-test/` اجرا می‌شود. نصب‌کنندهٔ HPR فقط سرویس این اسلات را فعال یا بازنشانی می‌کند. مسیر SQLite ورودی باید متعلق به Collector EURUSD باشد.

## اسلات آزمایشی

```bash
clear
git clone --branch feat/eurusd-chain-paper --single-branch https://github.com/sina1991/hpr.git /opt/hpr-eurusd-test
```

مسیر داده را از تنظیمات سرویس موجود پیدا کنید.

```bash
clear
systemctl cat hpr-eurousd@collect.service | rg 'Environment|ExecStart'
```

با root نصب کنید و مسیر نمونه را با مسیر Collector جایگزین کنید. اجرای مجدد همین دستور Snapshot را تازه می‌کند. داده و سلیقه‌های آزمایش در `/var/lib/hpr-eurusd-test` قرار دارند.

```bash
clear
bash /opt/hpr-eurusd-test/scripts/install-hpr-eurusd-test.sh /path/to/eurusd.sqlite3
systemctl is-active hpr-eurusd-test.service
curl -fsS http://127.0.0.1:8779/research/status
```

## ثبت در Projects

دستور زیر با همان دامنه و حساب اپراتور، مسیر جدید را به پیکربندی موجود Nginx اضافه می‌کند و لینک اسلات را به فهرست موجود Projects می‌افزاید. پس از اعتبارسنجی، فقط Nginx بازخوانی می‌شود.

```bash
clear
git clone --branch feat/eurusd-chain-paper --single-branch https://github.com/sina1991/login.git /opt/hpr-eurusd-test-login
eurusd_login_domain=$(sed -n 's/^domain=//p' /etc/30na-login/local/installation)
eurusd_login_operator=$(sed -n 's/^operator=//p' /etc/30na-login/local/installation)
bash /opt/hpr-eurusd-test-login/install.sh "$eurusd_login_domain" "" "$eurusd_login_operator" --hpr-eurusd-test
```

از Projects، گزینهٔ **HPR Test EURUSD** و سپس **زنجیرهٔ آزمایشی EURUSD** را باز کنید. بازهٔ UTC را تعیین کنید و بازپخش را اجرا کنید. در صورت خالی بودن فیلدها، دو ساعت پایانی Snapshot انتخاب می‌شوند. هر اجرا از موجودی ۳۰٬۰۰۰ دلار شروع می‌شود. دادهٔ دفتر معاملات این صفحه نتیجهٔ همان اجرای بازپخش است.

## مدل اجرا

- سیگنال به پایان کندل M1 با بدنهٔ حداقل ۶ پیپ نیاز دارد. ورود در اولین مشاهدهٔ قیمت پس از سیگنال انجام می‌شود.
- هدف همهٔ پله‌ها یک پیپ است. SLهای مراحل به‌ترتیب ۵ تا ۱۰، ۲٫۵ تا ۷٫۵، و ۳ تا ۸ پیپ هستند. سود ناخالص هدف هر پوزیشن به‌ترتیب ۱۶٫۶۶، ۳۰٫۶۶ و ۴۳٫۵۰ دلار است.
- TP قبل از پلهٔ ششم، پلهٔ بعد را در همان مشاهده و همان جهت باز می‌کند. TP ششم یا SL مرحلهٔ سوم، دوره را پایان می‌دهد. SL مراحل اول و دوم، مرحله را افزایش می‌دهد. پس از این انتقال‌ها، سیگنال از کندلی گرفته می‌شود که بعد از خروج شروع شده باشد.
- قیمت اجرای TP به سطح هدف محدود است. SL با قیمت مشاهده‌شده اجرا می‌شود. نتیجه شامل اسپرد bid/ask، کمیسیون، مدل مارجین یا قیمت‌های بین نمونه‌ها نیست. پس از شروع بازپخش، اولین شکاف پوشش آن را متوقف می‌کند و پوزیشن باز در نتیجه مشخص می‌ماند.
