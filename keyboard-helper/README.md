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

## IPC, версія 2 (029д)

Помічник приймає єдиний аргумент — Unix-сокет у /run/sklo-shell/ (каталог
0700, власник користувач сеансу). Він перевіряє власника peer; оболонка
перевіряє також PID свого QProcess. Не запускати root. Helper завершується
при розриві IPC або Wayland; оболонка перезапускає з відкладенням 2–30 с.
Код 42 — unavailable (інший input-method на seat або seat зник);
автоматичні повтори зупиняються. Коди 2/3/4 — неправильний запуск /
IPC / Wayland. Версія 1 відхиляється: оновлювати/відкочувати пару
оболонка + helper разом.

Рядки JSON ASCII, максимум 4096 байтів разом із LF, канонічний порядок
полів. Текст і app_id кодуються lowercase hex (не шифрування). Приклад
(синтетичні ідентифікатори й штамп; у реальному сеансі всі значення
перевіряються):

    {"v":2,"op":"focus","generation":1,"con":9,"pid":42,"app":"61"}
    {"v":2,"op":"text","ticket":1,"epoch":1,"serial":5,"active":1,"generation":1,"con":9,"pid":42,"app":"61","hex":"d197","mods":0}
    {"v":2,"op":"allow","ticket":1,"epoch":1,"serial":5,"active":1,"generation":1,"con":9,"pid":42,"app":"61","checked_ns":1234567890123}
    {"v":2,"op":"focus","generation":2,"con":0,"pid":0,"app":""}

Для key замість text — hex назви клавіші; preedit — hex і mods=0;
delete — замість hex/mods поля before та after (байти). mods: 1 Ctrl,
2 Alt, 3 обидва, лише активний термінальний контекст. Не дозволено
виконувати довільні команди. Чинний focus має ненульовий con; con=0
з порожнім app і pid=0 скасовує попереднє покоління.

Helper надсилає ready; state (serial, epoch, active, purpose, hint,
surrounding, length, cursor, anchor, activation_ns); check, accepted,
rejected (з ticket). Команда чекає check → новий GET_TREE оболонки →
allow. Дозвіл дійсний 100 мс від checked_ns (CLOCK_BOOTTIME), команда
500 мс; покоління, ticket, active, epoch та serial мають збігатися
перед виконанням. Зміна focus/control або IM-контексту відкидає
невиконане. Перед виконанням обробляються вже доступні кадри IPC.
Не більше однієї команди у роботі, без повторного надсилання.
029д-2 додає тільки в Python FIFO до 16 відкладених команд; C не
отримує наступну до accepted попередньої. Для password/PIN/terminal
не накопичуються відкладені команди. Кожна команда проходить свіжу
перевірку контексту і фокуса. При зміні контексту, покоління, приховуванні
чи IPC черга скидається; зміна serial під час незавершеної команди
також скасовує її та FIFO. Звичайний state після accepted дозволяє
підготувати наступну команду з актуальним serial.

В активному IME звичайний текст — commit_string + commit з чинним
serial. Backspace — delete_surrounding_text за свіжого безпечного
UTF-8 контексту, інакше virtual-keyboard. Delete/preedit заборонені
для секретного контексту. Неактивний fallback — лише явно дозволене
вікно; відомі password/PIN/terminal після deactivate та qterminal
без text-input не допускаються. Surrounding text не зберігається
і не передається: лише метадані, у чутливих полях — нульові.
Вміст введення, IPC та Wayland debug не журналюються.

Межі: гонку після останнього GET_TREE/allow до обробки compositor
звужено, не усунено. Після виконання команди helper викликає
wl_display_flush() перед accepted; при помилці (включно з EAGAIN)
завершує IPC/Wayland без accepted. Запит може бути передано частково;
не повторюємо його. Accepted не підтверджує обробку клієнтом. Virtual-keyboard працює на seat, а input-method-v2 не
повідомляє ID цільового вікна. Неактивний клієнт не повідомляє тип
поля. Це не гарантія доставки саме у потрібне вікно; потрібна жива
проба тільки з синтетичним текстом. Підтримка символів UA/EN/DE/RU
fallback не змінена. make test збирає wire/state/keymap та окремий
тест відкладеного IPC реального коду helper через socketpair.

Автопоказ у Python — евристика за часом. Файл touch містить лише
штамп CLOCK_BOOTTIME, без координат; перевірка прямокутника та
виключень для реального джерела не виконується. Синтетична перевірка
координат — лише зарезервована майбутня політика.

### 029е-1 — очищення буферів приймання

receive_commands використовує спільний вихід: локальний буфер recv
затирається завжди, буфер кадру — при всіх помилках (некоректний
байт, парсинг/обробка, EOF, вичерпання bounded drain), із скиданням
used. При успішному EAGAIN незавершений кадр мусить зберегтися до
наступного recv; завершений кадр затирається. Формат IPC v2 і код
аварійного завершення 3 не змінено. C socketpair перевіряє
фрагментацію через EAGAIN, некоректний байт, помилку розбору та
EOF, включно з нульовим буфером після відмови.


### 029ж-1 — повторний показ і трекпад

Робочий C-код та протокол v2 не змінено. Тест test-helper через
socketpair підтверджує: focus con=0 скасовує попередній дозвіл,
але не зупиняє state/epoch/activation_ns для deactivate/activate;
після нового focus стрілки активного password/PIN проходять
чинний check/allow і virtual-keyboard press/release/flush.
Для жесту пробілу QML передає лише key зі стрілкою без модифікаторів.
Чутливі контексти не отримують FIFO. Реальне отримання стрілок
Chrome та повторний показ на планшеті — окрема жива перевірка.
