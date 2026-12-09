# اجرای HPR Test کنار HPR اصلی

شاخهٔ `hprtest` داشبورد آزمایشی را روی `127.0.0.1:8767` اجرا می‌کند.
نصب اولیه از فایل SQLite زنده snapshot می‌گیرد. سرویس آزمایشی فایل
داده و دفتر ثبت Replay را در `/var/lib/hprtest` نگه می‌دارد.
اجرای دوبارهٔ نصب‌کننده دادهٔ آزمایشی موجود را حفظ می‌کند.
چارت زنده با `HPR_LIVE_DB_PATH` فایل Collector را فقط برای خواندن باز
می‌کند. Replay و Backtest از کپی آزمایشی استفاده می‌کنند. سرویس
باید مجوز عبور از پوشهٔ Collector و خواندن فایل SQLite را داشته باشد.

روی سرور HPR، با حساب root اجرا کنید.

```bash
git clone --depth 1 --branch hprtest https://github.com/sina1991/hpr.git /root/hprtest
bash /root/hprtest/scripts/install-hprtest.sh
```

برای افزودن کارت و مسیر آزمایشی به درگاه ورود مشترک موجود، نسخهٔ
درگاه را از شاخهٔ زیر نصب کنید.

```bash
hprtest_login_dir=$(mktemp -d)
git clone --depth 1 --branch feat/hprtest-project \
  https://github.com/sina1991/login.git "$hprtest_login_dir" &&
git -C "$hprtest_login_dir" switch --detach d99da588e0c05599d5938e59cdc1ffbd2d350171 &&
bash "$hprtest_login_dir/install.sh" x.30na.top --hprtest
```

از پنل پروژه‌ها کارت HPR-Test را باز کنید. داشبورد آزمایشی در
`https://x.30na.top/hprtest/` و داشبورد اصلی در
`https://x.30na.top/hpr/` در دسترس است. نصب‌کنندهٔ درگاه، درخواست بدون
نشست را برای صفحه و API آزمایشی بررسی می‌کند. در به‌روزرسانی‌های بعدی
درگاه از نسخه‌ای استفاده کنید که مسیر HPR Test را از فهرست پروژه‌ها می‌سازد.
