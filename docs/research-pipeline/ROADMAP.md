# مراحل توسعه (۱۲ مرحله، ۱۰ داشبورد)

| فاز | ماژول | خروجی / معیار پذیرش |
|---|---|---|
| 01 | Core Architecture | رجیستری Job و قرارداد بسته، idempotency، پوسته مشترک، انتقال معتبر |
| 02 | Historical Data | snapshot داده مستقل، پوشش روزها، cache، checksum، خطا/Resume، تشخیص تکرار |
| 03 | Strategy Configuration | انتخاب استراتژی، signal/entry، SL مبتنی بر منطق استراتژی در ورود، RR و management، grid |
| 04 | Backtest Quality & Execution | کنترل داده و look-ahead، spread/slippage/commission، initial/equity risk، مشخصات اجرا |
| 05 | Optimization | تمام ترکیب‌ها، progress، checkpoint، گزارش و equity، فقط آموزش |
| 06 | Advanced Scenario Selection | همه متدهای رتبه‌بندی، Pareto، فیلتر و مجموعه نامزد |
| 07 | OOS | آزمون خارج نمونه مستقل از آموزش، همه دامنه‌های انتخاب، گزارش مقایسه |
| 08 | Robustness | sensitivity، هزینه، Walk Forward، Monte Carlo؛ معیارهای پذیرش |
| 09 | Final Validation | holdout دست‌نخورده، نامزد قفل‌شده، عدم تکرار تنظیم روی holdout |
| 10 | Forward / Paper | بررسی پیش‌رونده بدون معامله واقعی |
| 11 | Final Report | نتایج، provenance، عدم قطعیت، رد یا پذیرش، JSON/CSV/PDF |
| 12 | Integration / Projects | صفحه پروژه‌ها دسته‌بندی‌شده، SSO، نصب، مهاجرت و پذیرش کامل |

هر فاز: تغییرات و تست مستقل، مستندات و AGENTS.md، ثبت SHA، سؤال ادامه یا تحویل به ایجنت جدید. فازهای ۱ تا ۱۰ تکمیل و منتشر شده‌اند. فاز ۱۱ پیاده‌سازی شده است و مرحله ۱۲ پس از تأیید کاربر آغاز می‌شود.
