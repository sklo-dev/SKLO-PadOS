# 029б — Wayland-помічник клавіатури

Статус: кандидат для приймальної проби, не встановлено. Один непривілейований процес, одне Wayland-з'єднання, один seat. Власні C-джерела; XML взято без змін із wlroots 0.18.2-3, Debian:
- https://sources.debian.org/data/main/w/wlroots/0.18.2-3/protocol/input-method-unstable-v2.xml
- https://sources.debian.org/data/main/w/wlroots/0.18.2-3/protocol/virtual-keyboard-unstable-v1.xml

Ліцензійні повідомлення залишено в XML. Немає копіювання реалізації Squeekboard/wvkbd.

## Збирання (Debian 13, amd64, не на планшеті)

На машині збирання потрібні: build-essential, pkg-config, libwayland-dev,
libwayland-bin (wayland-scanner), libxkbcommon-dev, linux-libc-dev.
Не встановлювати пакети на планшеті. Зібрати в Debian 13 або сумісному sysroot:

    make -C keyboard-helper
    make -C keyboard-helper test

Згенеровані заголовки, код протоколів і бінарні файли — у build/ (ігноруються Git).
Звичайний runtime: libc6, libwayland-client0, libxkbcommon0; перед
встановленням звірити наявність і ABI на планшеті (ldd/readelf), не додавати пакети.

## IPC, версія 1

Помічник приймає єдиний аргумент — Unix-сокет у /run/sklo-shell/ (каталог
0700, власник користувач сеансу). Він перевіряє власника peer; оболонка
перевіряє також PID свого QProcess. Не запускати root. Helper завершується
при розриві IPC або Wayland; оболонка перезапускає з відкладенням 2–30 с.
Код 42 — unavailable (інший input-method на seat або seat зник);
автоматичні повтори зупиняються, щоб не змагатися з іншим власником.
Коди 2/3/4 — неправильний запуск / IPC / Wayland.

Рядки JSON ASCII, максимум 4096 байтів разом із LF. Команди мають точний
порядок полів; UTF-8 текст кодується lowercase hex (не шифрування). Не
дозволено виконувати довільні команди. Наприклад:

    {"v":1,"epoch":1,"op":"text","hex":"d197","mods":0}
    {"v":1,"epoch":1,"op":"key","hex":"4261636b7370616365","mods":0}
    {"v":1,"epoch":1,"op":"delete","serial":5,"before":2,"after":0}
    {"v":1,"epoch":1,"op":"preedit","hex":"61","mods":0}

mods: 1 Ctrl, 2 Alt, 3 обидва. Для IME звичайний текст — commit_string,
commit з актуальним serial (лічильником done); preedit і delete підтримані
протокольно, UI їх поки не викликає. Backspace — віртуальна клавіша для
збереження штатного видалення виділення. Delete дозволено лише при
підтвердженому surrounding без виділення, з актуальним serial і коректними межами UTF-8;
у секретному контексті delete/preedit заборонені. Термінал/модифікатори,
спецклавіші, неактивний text-input — virtual-keyboard.

Події helper: ready; state (serial, epoch, active, purpose, hint,
surrounding, length, cursor, anchor); rejected. Зміна контексту
(activate/deactivate у done) змінює epoch, стара команда відхиляється.
Вміст surrounding_text не зберігається і не передається: лише довжина,
межі та індекси, а в password/PIN/hidden/sensitive всі метадані обнулені.
Вміст введення, IPC та Wayland debug не журналюються. Не вмикати
WAYLAND_DEBUG або трасування IPC із реальними паролями.

Межі: без зовнішнього дотику, без гарантії доставки при зміні focus
між відправленням і обробкою compositor. Немає буфера повторного
надсилання. Virtual-keyboard fallback підтримує символи поточних
розкладок UA/EN/DE/RU, знаки та спецклавіші; решта Unicode через
commit_string за наявності text-input. Клієнти, які вимагають
фізичних скан-кодів для всіх символів, потребують живої перевірки.
