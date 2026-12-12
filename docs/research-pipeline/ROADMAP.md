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

هر ۱۲ فاز پیاده‌سازی شده‌اند. وضعیت آزمون محلی و مراحل پذیرش روی VPS در [تحویل مرحله ۱۲](STAGE-12-HANDOFF.md) آمده است.

## Batch Research ۴ و ۵

[پیش‌نمایش و تأیید](BATCH-STAGE-04-HANDOFF.md) و [اجرا و بازیابی](BATCH-STAGE-05-HANDOFF.md) برای Grid روی Training با ۱۵۴ شناسه در Strategy Configuration. گردش کامل تکی فقط Range Breakout است. مقایسه گروه‌ها در مرحله ۶ باقی است.

[گزارش مقایسه OOS](BATCH-STAGE-06-HANDOFF.md) و [آزمون و وظایف ایجنت‌ها](BATCH-STAGE-07-HANDOFF.md).
