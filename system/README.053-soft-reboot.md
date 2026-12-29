# 053 — Відновлення пристроїв після м’якого перезапуску; екранна клавіатура

## А. Чому потрібне виправлення

За спостереженням керівника розробки 10.12.2026 (два м'які перезапуски
Mi Pad 2), ядро та пристрої залишилися активними, а bluetooth.target,
sound.target, tpm2.target, systemd-rfkill.socket та служби backlight не
були підняті повторно. Ручний запуск bluetooth.target і sound.target
повернув Bluetooth і звук. Це вихідні дані доручення, не новий живий тест.

У systemd 257 властивість менеджера SoftRebootsCount (uint32, додано у 256)
означає кількість успішних м'яких перезапусків від останнього повного
завантаження; початкове значення 0. systemd.device(5) пояснює, що
SYSTEMD_WANTS активується при першому переході пристрою в активний стан,
а не просто при появі чи зміні цієї властивості в udev. Тому повторний
udevadm trigger --action=add навіть із фільтрами підсистем не гарантує
запуск Wants для вже plugged пристроїв. Він також виконує інші правила udev,
може повторити дії сторонніх служб і додати затримки. Замість цього
відправляємо адресні завдання systemd за перевіреним переліком.

Джерела (версія 257):
- https://www.freedesktop.org/software/systemd/man/257/org.freedesktop.systemd1.html
- https://github.com/systemd/systemd/blob/v257/man/org.freedesktop.systemd1.xml
- https://www.freedesktop.org/software/systemd/man/257/systemd.device.html
- https://github.com/systemd/systemd/blob/v257/rules.d/99-systemd.rules.in
- https://github.com/systemd/systemd/blob/v257/units/tpm2.target
- https://github.com/systemd/systemd/blob/v257/units/systemd-rfkill.socket
- https://github.com/systemd/systemd/blob/v257/units/systemd-backlight%40.service.in
- https://www.freedesktop.org/software/systemd/man/257/systemctl.html

## Як працює

sklo-soft-reboot-fixup.service — окремий oneshot WantedBy=multi-user.target.
Не потребує мережі, udev-settle чи очікування готовності пристроїв.
Помічник перевіряє systemctl show --property=SoftRebootsCount --value.
0 — нічого не запускає; недоступне або некоректне значення — попередження
в журналі та пропуск. Позитивне значення — перевірка фактично наявних
пристроїв через sysfs:

| Ознака | Запит на запуск |
| --- | --- |
| /sys/class/bluetooth/hciN (N — цифри) | bluetooth.target |
| /sys/class/sound/controlCN (N — цифри) | sound.target |
| /sys/class/tpmrm/tpmrm0 та символьний /dev/tpmrm0 | tpm2.target |
| /sys/class/misc/rfkill та символьний /dev/rfkill | systemd-rfkill.socket |
| кожна наявна тека /sys/class/backlight/NAME | systemd-backlight@backlight:NAME.service |

TPM перевіряється саме за tpmrm0, бо штатний tpm2.target має
Wants= та After=dev-tpmrm0.device. Якщо є лише tpmrm1, не запускаємо
ціль з відсутньою залежністю. Для backlight використовуємо буквальне
ім'я екземпляра з правил udev 257; небезпечні/нетипові імена пропускаємо
з попередженням. Кілька BT-контролерів чи звукових карт не дублюють цілі.
Символьні посилання класів sysfs на реальні пристрої допускаються;
неробочі посилання та записи іншого типу не враховуються.

Запускаємо системні, а не користувацькі цілі. Не примушуємо Bluetooth
бути Powered=yes, не змінюємо стан rfkill вручну, профілі звуку чи
яскравість. Штатні rfkill/backlight служби можуть відновити збережені
налаштування, як при звичайному завантаженні.

Усі знайдені юніти передаються одним викликом systemctl --no-block
--job-mode=fail start. Звичайний start не перезапускає активну службу;
fail не замінює конфліктні завдання менеджера. У systemd 257 цей виклик
надсилає окреме завдання для кожного імені та не чекає виконання.
Можливий частковий успіх; помилка подання журналюється, пізні помилки
прийнятих завдань журналює сам systemd. Рядок requested не означає,
що всі пристрої вже відновили роботу. Не додаємо повторних спроб,
залежностей від відновлюваних юнітів чи нових пакетів.

Дві команди systemctl обмежені 1 с + 0,2 с до SIGKILL кожна.
TimeoutStartSec=4s і TimeoutStopSec=1s обмежують oneshot за штатного
керування процесами; ExecStart=- та код 0 помічника при звичайних
помилках, WantedBy (не RequiresBy) — помилка не провалює старт системи.
multi-user.target може чекати завершення самого короткого помічника,
а не готовності відновлюваних юнітів. Непереривне очікування ядра
не гарантується перервати тайм-аутом. Реальний час не виміряно.

Помічник запускається при кожній новій boot transaction, не залишається
active після завершення. Лічильник позитивний до повного завантаження,
тому явний повторний start служби також дозволяється у поточному
сеансі після soft-reboot. Пізню появу пристроїв обробляють звичайні
механізми udev; додаткового моніторингу тут немає. Якщо пристрій був
відсутній під час перевірки, а udev не підняв потрібний юніт згодом,
потрібна окрема діагностика, не автоматичний перезапуск драйвера.

## Б. Екранна клавіатура

У shell/config/sway.conf поруч із наявним налаштуванням розкладок
додано (перед exec squeekboard):

    exec gsettings set org.gnome.desktop.a11y.applications screen-keyboard-enabled true

Це закріплює ручне налаштування в автозапуску sway, без нових пакетів
або змін клавіатури оболонки. Команди exec в sway запускають процеси
асинхронно: текстовий порядок не є гарантією, що запис gsettings
завершився до запуску Squeekboard. Виконано саме погоджений окремий
рядок; реальне спрацювання перевірити в сторонніх програмах. Рядок
exec, не exec_always: звичайне перезавантаження конфігурації sway
не замінює перевірку нового сеансу.

## Встановлення та перевірка (лише за окремим дозволом)

Підготувати резервні копії чинних файлів з правами та SHA-256,
переконатися, що фактичний сеанс читає потрібний конфіг sway.
Згідно з 025, типовий встановлений шлях — /opt/sklo-shell/sway.conf;
не підміняти чужий конфіг, якщо фактичний ExecStart має інший шлях.

| Файл у репозиторії | Призначення | Режим |
| --- | --- | --- |
| system/usr/local/sbin/sklo-soft-reboot-fixup | /usr/local/sbin/sklo-soft-reboot-fixup | root:root 0755 |
| system/etc/systemd/system/sklo-soft-reboot-fixup.service | /etc/systemd/system/sklo-soft-reboot-fixup.service | root:root 0644 |
| shell/config/sway.conf | конфіг чинного сеансу sway | 0644; зберегти чинного власника |
| system/tests/test_soft_reboot_fixup.py | тести, не встановлювати | 0644 |
| system/README.053-soft-reboot.md | документація, не встановлювати | 0644 |

Після копіювання (не використовувати enable --now):

    sudo systemctl daemon-reload
    sudo systemctl enable sklo-soft-reboot-fixup.service
    systemctl show --property=SoftRebootsCount --value
    systemctl cat sklo-soft-reboot-fixup.service

Перед перезапуском зберегти роботу, забезпечити фізичний доступ та
живлення. Лише за окремим дозволом виконати:

    sudo systemctl soft-reboot

Після нового входу у сеанс:

    systemctl show --property=SoftRebootsCount --value
    journalctl -b -u sklo-soft-reboot-fixup.service
    systemctl status bluetooth.target sound.target tpm2.target systemd-rfkill.socket --no-pager
    systemctl list-units 'systemd-backlight@*.service' --all --no-pager
    bluetoothctl show
    wpctl status
    gsettings get org.gnome.desktop.a11y.applications screen-keyboard-enabled

Звірити наявність відповідних пристроїв, очікуваний лічильник і записи
requested, фактичний стан Bluetooth (якщо він був увімкнений),
відтворення звуку, яскравість, стан rfkill та TPM за наявності.
Перевірити виклик Squeekboard у текстовому полі сторонньої програми.
Виміряти тривалість від початку soft-reboot до робочого дому, порівняти
з попередньою. journalctl -b охоплює поточний повний boot, а не лише
останній soft-reboot; зіставляти записи за часом і лічильником.
Не виконувати повний reboot після сну лише для тесту: чинні застереження
037 щодо i915 залишаються.

Відкат: disable sklo-soft-reboot-fixup.service, прибрати лише нові
помічник і юніт, daemon-reload, повернути з копії sway.conf. Не зупиняти
sklo-gpu-release та не перезапускати інші служби. Відкат конфігу не
скасовує вже записане користувацьке gsettings; за окремим рішенням
людини повернути саме попереднє значення (було true при ручній
перевірці). Наступний перезапуск/перезапуск сеансу — окремий дозвіл.

## Тести

    (umask 0002; cd system && python -B -m unittest discover -s tests)
    (umask 0022; cd system && python -B -m unittest discover -s tests)
    (umask 0002; cd shell && QT_QPA_PLATFORM=offscreen python -B -m unittest discover -s tests)
    (umask 0022; cd shell && QT_QPA_PLATFORM=offscreen python -B -m unittest discover -s tests)

Новий test_soft_reboot_fixup.py використовує синтетичний корінь, підроблений
systemctl та справжній timeout; перевіряє лічильник, відбір обладнання,
помилки, тайм-аут, юніт і рядок sway. Не запускає системні юніти
чи перезапуск у тестах. Реальна транзакція PID 1, готовність пристроїв,
звук та Squeekboard потребують приймальної перевірки на планшеті.
sklo-sleep-xhci, sklo-gpu-release, sklo-netconsole, ядро і CI не змінено.


## 062 — порядок запуску клавіатури (відкладено до узгодження гілок)

У базі a6d2545 відсутній osk-start.sh: конфіг містить окремі exec gsettings
та прямий exec squeekboard. Вони асинхронні, тому текстовий порядок не
гарантує завершення gsettings. За забороною змінювати рядок запуску
клавіатури 029б у 062 ці три рядки не змінено. Під час інтеграції потрібно
звірити фактичний osk-start.sh із 029б і забезпечити завершення gsettings
до запуску Squeekboard в одному ланцюжку; перевірити обидві розкладки та
появу клавіатури після soft-reboot. 062 не заявляє цього виправлення.
