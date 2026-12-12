# 029б — наша клавіатура для зовнішніх програм

Кандидат на основі дослідження docs/research/029-klaviatura.md, f4eb5fa.
Не змінює внутрішній KeyboardBridge 029а/в, власний Термінал та сховище
секретів. Спільний KeyboardPanel.qml і keyboard-layouts.json, окремий
канал зовнішнього введення. Helper володіє input-method та virtual-keyboard;
оболонка володіє QML, локальним IPC і життєвим циклом процесу.

## Режим і відкат

Поле у /opt/sklo-shell/config/shell.json (типово, якщо відсутнє — squeekboard):

    "external_keyboard": "squeekboard"

Опційно "sklo". Це налаштування цілого сеансу: не міняти його під час
старту sway/оболонки. Відокремленого UI-перемикача поки немає. Sway
викликає osk-start.sh, який запускає тільки Squeekboard у типовому режимі.
У SKLO режимі оболонка створює helper лише з доступним layer-shell.
Menu через osk-toggle.sh: SKLO — tick у sway (за наявності сокета),
Squeekboard — наявний D-Bus. Не запускати двох input-method одночасно.
У разі unavailable, зникнення адаптера чи відсутності бінарного файла
не запускати Squeekboard як автоматичний конкурент: повернути режим
і виконати окремо погоджений перезапуск всього сеансу sway.

## Політика показу (прототип)

Sway 1.10 IPC не повідомляє достовірний дотик саме в зовнішнє текстове
поле. Не показуємо клавіатуру самовільно на activate, автофокус чи
повернення до вікна. Menu явно показує/ховає у зовнішньому workspace;
перед показом перевіряємо актуальний зовнішній focus через sway GET_TREE;
зміна контексту IM, deactivate, перехід між workspace, зміна focus,
Home/накладка/втрата IPC ховають панель. Для клієнта без text-input
Menu дає virtual-keyboard fallback (qterminal — terminal за app_id,
якщо подія focus отримана; інакше text). Це свідомий відступ від
запропонованих 700 мс: глобальний evdev-слухач не додається, бо він
не знає, яке Wayland-вікно фактично отримало дотик. Для touch-only
потрібен сигнал compositor-side, який корелює touch target з text-input;
це не перевірено і виходить за поточні межі.

Розкладки: content_purpose/hint мапуються на наявні URL/email/number/
password/PIN/date/time/terminal тощо. Прихований/чутливий текст —
password (PIN лишається PIN). Панель створюється в тому самому
QQmlEngine через наявний LayerSurfaces + LayerSurface.qml, прив'язана
до нижнього/лівого/правого країв, зона дорівнює висоті панелі,
KeyboardInteractivityNone. При закритті поверхню знищує LayerSurfaces.
Відсутність перехоплення фокусу, фактична exclusive zone і fullscreen
Chrome — ще не перевірені на sway планшета. Offscreen тест не доводить
коректність Wayland. Секрети не журналюються. Вибрана мова зовнішньої панелі зберігається в межах сеансу. Trackpad на пробілі для
зовнішнього режиму вимкнений, локальний шлях не змінено.

## Встановлення — лише після дозволу

Зібрати helper у сумісному Debian 13 amd64 середовищі
(див. ../keyboard-helper/README.md), перевірити залежності, SHA-256,
режим файлів та попередній стан. Розмістити двійковий файл
/opt/sklo-shell/keyboard-helper/sklo-keyboard-helper, root:root 0755.
Оболонка та скрипти — за чинною процедурою розгортання, зберегти
режими main.py та наявних bin/*.sh; новий osk-start.sh — 0755.
Фактичний sway.conf — /opt/sklo-shell/sway.conf, не шлях прикладу.
RuntimeDirectory /run/sklo-shell має залишатися 0700, andriy.
Не встановлювати нічого під root як процес helper, не додавати пакетів.
Зберегти Squeekboard і попередні файли. Відкат: режим squeekboard,
відновити попередні конфігурацію/файли при потребі, окремо погоджений
перезапуск сеансу. Не робити цього автоматично.

## Ручна приймальна проба (спершу синтетичний текст)

1. Перевірити, що default Squeekboard працює, Menu і блокування накладок.
2. У режимі SKLO перевірити один helper, відсутність Squeekboard,
   сокет 0600, відсутність root та сторонніх мережевих з'єднань.
3. Chrome (Wayland IME): Google search, адресний рядок, textarea,
   синтетичне поле password. Menu; UA/EN; ї/ґ/є/і; Enter, Tab,
   Backspace з утриманням, виділення і заміна, стрілки, hide.
4. Перевірити, що Chrome зменшується, фокус залишається в його полі,
   закриття прибирає exclusive zone. Перевірити окремо fullscreen.
5. Перевірити, що autofocus, перехід між програмами, Home, Dock,
   switcher, шторка, power/alarm overlay не спричиняють показу чи
   введення в інше вікно. Після deactivate Menu можна викликати знову.
6. Qterminal без text-input: явний Menu, UA/EN, Ctrl+C, Esc, стрілки,
   Tab; перевірити окремо внутрішній Термінал 028 та секретні поля.
7. Завершення helper/рестарт оболонки, unavailable, сон/пробудження,
   RSS/CPU/затримка; перевірити лише безпечні діагностичні повідомлення.
   Не застосовувати реальні паролі, поки ізоляцію не прийнято.

Автоматичні: make -C keyboard-helper test; у shell — QT_QPA_PLATFORM=offscreen
python -B -m unittest discover -s tests під umask 0002/0022. Нові тести
перевіряють кодек IPC, призначення розкладок, приватність, Menu, підставний
helper і реальну offscreen QML-панель. Живі Wayland globals, поведінка
Chrome, споживання пам'яті, compositor-side touch intent та робота
під suspend/resume не доведені.
