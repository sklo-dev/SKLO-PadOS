<!-- SPDX-License-Identifier: CC-BY-SA-4.0 -->
# 057 — плавний старт оболонки

## Вихідний стан

12.12.2026 на планшеті: заставка виробника → Plymouth sklo-pad (10,3 с) → звичайний plymouth quit (13,32 с) → getty@tty1 (13,52 с) → sklo-shell (13,53 с; seatd приймає sway близько 15,18 с) → чорний екран із курсором → Qt. Це наданий журнал, а не виміри цієї роботи.

Базовий unit вперше внесено до репозиторію з дослівної копії планшета, наданої керівним чатом. SHA-256 копії до змін: `8d2993bd1f9c5c25c026fad8071ec0d8c1e7f1c7cd1239edd44d3b57855210e6`. Збережено User/Group, video/render, RuntimeDirectory і права, WorkingDirectory, LIBSEAT_BACKEND, HOME, локаль, початковий ExecStart, RestartSec та WantedBy. Drop-in 025-audio.conf не змінено: фактичний ExecStart надалі dbus-run-session → audio-session.py → sway, KillMode=control-group.

## Передача екрана і VT

- `Conflicts=getty@tty1.service` та `After=getty@tty1.service`: при одночасних запитах запускаємо оболонку, а не login на її VT. Збережено `Wants=getty@tty2.service` (без After для tty2); аварійний вхід на іншій VT не конфліктує. getty@tty1 не маскуємо і не вимикаємо кодом. Важливо: ручний запуск конфліктного getty@tty1 може зупинити оболонку; перевірити також поведінку autovt/logind при поверненні з tty2. seatd, а не новий TTYPath або примусовий chvt, і далі володіє VT. Фізичну tty2 ще не перевірено.
- Вилучено `After=plymouth-quit-wait.service`: ця служба чекає завершення plymouthd, а оболонка тепер бере участь у завершенні. `After=plymouth-start.service` не запускає Plymouth самостійно; `Before=plymouth-quit.service` впорядковує штатне завершення після обмеженого ExecStartPost. Не конфліктуємо з plymouth-quit, не маскуємо його і не змінюємо vendor unit: якщо оболонка не бере участі у завантаженні, звичайний шлях лишається. Старт getty@tty2 не є передумовою старту оболонки.
- При активному plymouthd ExecStartPre запускає незалежний одноразовий таймер (без --block, з --job-mode=fail), потім `plymouth deactivate`. Це передає можливість взяти DRM, не викликаючи звичайного приховування заставки перед sway. Якщо deactivate не вдався — звичайний quit. Усі виклики обмежені timeout із kill-after 1s.
- **01 (друге коло):** ExecStartPost завжди перевіряє GET_OUTPUTS (активний DSI-1 і додатні розміри current_mode), навіть після restart/soft-reboot без plymouthd. До 20 с (4 с штатного очікування аудіо, запас на повільний запуск і IPC; зовнішній timeout обмежує завислу аудіообгортку). Помічник працює під andriy через setpriv, не root. Не готово — звичайний quit best effort та exit 1; systemd зупиняє весь cgroup і повторює запуск. Готово — тільки тоді косметичний retain-splash, його помилка не вбиває справну оболонку. Це ознака готового виходу, не доказ першого кадру Qt.
- **15:** pre чекає успішного завершення job старту таймера (systemctl --job-mode=fail, timeout 2 с); за невдачі звичайний quit, без deactivate. Таймер залишається незалежним, 35 с від активації; штатний plymouth-quit не змінено.
- Restart=always (навіть несподіваний чистий вихід sway після retain-splash; явний stop/restart systemd не викликає зайвого автозапуску), RestartMode=direct (systemd >=254), RestartSec=5, StartLimitBurst=3/StartLimitIntervalSec=180s, TimeoutStartSec=40s, TimeoutStopSec=10s. Три невдалі швидкі спроби в межах вікна; після тривалої успішної роботи лічильник природно оновлюється. ExecStopPost завершує Plymouth при помилці. Direct пропускає OnFailure під час автоматичних повторів; остаточна відмова запускає sklo-shell-recovery.service. Він перевіряє ActiveState=failed, завершує Plymouth, повторно перевіряє стан, запускає getty@tty1 через --job-mode=fail та перемикає VT1 через chvt. Після успішного chvt створює атомарний wake-запит у наявній безпечній теці /run/sklo-powerkey (власник служби, 0755), щоб наявний powerkey міг увімкнути підсвітку. Якщо теки немає, tty1 усе одно повертається; powerkey не змінено. Не стартує оболонку, не маскує getty, не виконує reset-failed автоматично. Після усунення проблеми адміністратор з SSH/tty2 може окремо погоджено виконати systemctl reset-failed sklo-shell і systemctl start sklo-shell (Conflicts прибере getty@tty1).
- Фізичний завислий DRM/i915 не лікується одним quit, бо retain-splash уже завершує демон. Аварійна консоль тепер повертається після остаточної відмови служби, але фізичне зображення VT залежить від драйвера; tty2/SSH залишаються запасом. Не змінено GPU release, soft-reboot fixup, seatd, sklo-powerkey.

## Тло й курсор

Перші команди sway.conf — `seat seat0 xcursor_theme sklo-start-transparent 24` і `output * bg #000000 solid_color`. Чорне тло через наявний swaybg; окрему копію заставки не створюємо, бо масштаб/орієнтація та анімація можуть відрізнятися, а зайвий процес/зображення не потрібні. Тема — 120 байтів стандартного Xcursor: по одному повністю прозорому ARGB-пікселю для nominal size 24 і 48 (масштаб 2), left_ptr та відносні symlink default, arrow, top_left_arrow. Inherits=default. Бінарний файл збережено в Git: не потрібно генерувати або встановлювати пакети на планшеті. XCURSOR_PATH додає каталог shell/cursors перед звичайними шляхами тем. При копіюванні shell/ зберігати всі ці файли/посилання.

Прибрано штучний cursor move; старий hide_cursor 1000 лишився (нуль означає вимкнути приховування, не миттєво приховати). startup-display.py у режимі --cursor підписується на sway IPC input/shutdown перед GET_INPUTS. Реальна миша/тачпад (pointer/touchpad з libinput, без вбудованого FTSC1000) уже підключені або з'явились — фіксована команда seat seat0 xcursor_theme default 24; помічник завершується. Без миші він спить на IPC, не опитує evdev і не створює таймерів. Віртуальний вказівник без libinput не відновлює тему. На reload exec_always і lock на конкретний SWAYSOCK не допускають дублювання; при помилці IPC намагаємось повернути звичайну тему (краще курсор, ніж невидима миша). **10/16 (друге коло):** до трьох спроб відновлення (IPC до 2 с кожна, паузи 0,2/0,5 с), без нескінченного циклу. Маркер startup-cursor-visible.<SWAYSOCK> у приватному XDG_RUNTIME_DIR створюється до першої спроби; після від'єднання миші та reload повторно відновлюємо видиму тему незалежно від GET_INPUTS. При збої watcher теж надаємо перевагу видимому курсору. Після нового сеансу маркер не переноситься. Якщо усі три IPC-спроби провалились, журнал і повтор при reload; видимість при несправному IPC не гарантована. Старий hide_cursor ховає курсор при бездіяльності.

sway експортує XCURSOR_THEME/XCURSOR_SIZE від seat0 до XWayland та дочірніх процесів, тому для Squeekboard і Qt (і програм, що стартують з Qt) явно задано XCURSOR_THEME=default XCURSOR_SIZE=24. Не змінено gsettings, Home/Back/Menu, Wayland/Layer Shell, правила fullscreen. Це зберігає звичайні клієнтські курсори при під'єднанні миші; не обіцяємо приховати довільний клієнтський курсор після появи його вікна. Перший кадр compositor і фактичне оновлення XWayland при перемиканні теми треба підтвердити відео/мишкою на планшеті.

### 29.12.2026 — старт і вимкнення без проміжних екранів

Чинне замість абзацу про чорне тло вище. Відео 12.12: між заставкою й оболонкою близько 5 с порожнього екрана (sway готовий на 19,1 с, перший кадр QML — на 24,7 с), а при вимкненні видно повідомлення ядра.

- Етапи старту (задум Андрія): логотип виробника → напис на чорному (Plymouth) → шпалери з тим самим написом (sway) → Домівка замість напису.
- Третій етап: `startup_still.prepare()` в audio-session.py до запуску sway обирає `shell/startup/start-day.png` чи `start-night.png` за правилами теми оболонки, ставить посилання `/run/sklo-shell/start.png` і наперед читає swaybg з диска, щоб напис зникав якнайкоротше. Після першого кадру QML `shell-supervisor.py` ставить чорне тло, щоб напис не проступав на порожньому просторі.
- Змінились шпалери, кольори чи напис — перегенерувати `QT_QPA_PLATFORM=offscreen python3 shell/startup/make-still.py` (test_113 це перевіряє).
- Повідомлення ядра накопичувались на tty1 (sklo-netconsole піднімає рівень printk) і з'являлись, коли sway звільняв екран. Перший `ExecStartPre` відкриває вільний tty12 (без цього ядро пише на поточний екран), спрямовує їх туди (`setlogcons 12`) і очищує tty1. Журнал, netconsole і pstore їх отримують, як раніше. Повернути на поточний екран: `sudo setlogcons 0`.
- Блимання логотипа виробника (перехід simpledrm → i915) не змінено.

## Приймання (лише після окремого дозволу людини)

Перед встановленням: зберегти фактичні sklo-shell.service, 025-audio.conf, sway.conf, стан enable getty@tty1; перевірити, що хеш базового unit відповідає наведеному. Перевірити systemd >=254 (RestartMode=direct), /usr/bin/chvt, наявність /usr/bin/plymouth, /usr/bin/timeout, /usr/bin/setpriv, /usr/bin/systemctl, swaybg, системної теми default; точні версії/підтримку CLI і повний граф:

```sh
systemctl cat sklo-shell.service plymouth-start.service plymouth-quit.service plymouth-quit-wait.service seatd.service getty@tty1.service getty@tty2.service sklo-gpu-release.service
systemctl get-default
systemctl is-enabled getty@tty1.service getty@tty2.service
systemctl show sklo-shell.service -p After -p Before -p Conflicts -p Wants -p OnFailure -p ExecStart -p RuntimeDirectoryPreserve -p KillMode
```

Перевірити конфіг на планшеті наявним sway --validate з тим самим XCURSOR_PATH, під непривілейованим користувачем і з правильним шляхом конфігу; не запускати другий живий compositor. Перевірити systemd-analyze verify з фактичними unit-файлами перед наступним завантаженням.

Після погодженого встановлення та reboot:
1. Відео від кнопки живлення до першого кадру оболонки: немає login/тексту на tty1, заставка до передачі DRM, чорний проміжок без курсора. Порівняти тривалість і журнал із 12.12.
2. Без миші, з мишею до старту, hotplug миші/тачпада після старту, рух і від'єднання. Тест Squeekboard та клієнтів Wayland/XWayland, reload конфігу.
3. Перевірити tty2 через Ctrl+Alt+F2 або chvt 2 з SSH, login, повернення на tty1. Перевірити, що служба оболонки лишилось активним; з меню живлення/зарядки (tty8) повертається правильна VT, без запуску getty на tty1.
4. Штатний restart оболонки, soft-reboot (037/053), реальний hardware shutdown/reboot — окремі погоджені перевірки; зберігаються звук, Squeekboard, Back/Home, GPU release. Перевірку навмисної відмови оболонки робити тільки з доступним SSH/tty2 і планом відкату.
5. Переглянути журнал без втручання:

```sh
journalctl -b -u sklo-shell -u sklo-shell-recovery -u sklo-splash-guard.timer -u sklo-splash-guard.service -u plymouth-start -u plymouth-quit -u plymouth-quit-wait -u getty@tty1 -u getty@tty2 -u seatd
systemctl is-active sklo-shell getty@tty1 getty@tty2
cat /sys/class/tty/tty0/active
```

## Відкат

Через SSH/tty2, після дозволу: зупинити sklo-splash-guard.timer, sklo-splash-guard.service і sklo-shell-recovery.service, відновити резервну копію початкового /etc/systemd/system/sklo-shell.service (не просто видалити — до 057 він існував поза Git), старий sway.conf; 025-audio.conf залишити. Видалити два unit-файли запобіжника та sklo-shell-recovery.service, після чого systemctl daemon-reload. Якщо getty@tty1 був додатково вимкнений під час встановлення, повернути його попередній стан (systemctl enable getty@tty1.service, unmask лише якщо його справді маскували). Нові файли теми/помічника неактивні в старому конфігу; їх можна видалити при поверненні коду. Відновити tty1 за потреби, потім погоджений restart оболонки чи reboot. Не змінювати ядро/cmdline/bootloader/initramfs або Plymouth theme.

## Джерела

- systemd.unit(5), порядок Before/After, Conflicts, Wants, OnFailure/JobMode: https://www.freedesktop.org/software/systemd/man/latest/systemd.unit.html
- systemd.service(5), ExecStartPost у порядку запуску, ExecStopPost при помилці, префікси команд: https://www.freedesktop.org/software/systemd/man/latest/systemd.service.html
- systemd.exec(5), SERVICE_RESULT: https://www.freedesktop.org/software/systemd/man/latest/systemd.exec.html
- systemd.timer(5), OnActiveSec/AccuracySec/RemainAfterElapse: https://www.freedesktop.org/software/systemd/man/latest/systemd.timer.html
- plymouth(1), deactivate/quit/--retain-splash/--ping/--wait: https://manpages.debian.org/unstable/plymouth/plymouth.1.en.html
- Plymouth daemon source, deactivate renderer та retain splash: https://cgit.freedesktop.org/plymouth/tree/src/main.c
- sway-input(5): https://manpages.debian.org/trixie/sway/sway-input.5.en.html ; sway-output(5): https://manpages.debian.org/trixie/sway/sway-output.5.en.html ; sway-ipc(7): https://manpages.debian.org/trixie/sway/sway-ipc.7.en.html
- Xcursor(3), формат, aliases і XCURSOR_PATH: https://manpages.debian.org/trixie/libxcursor-dev/Xcursor.3.en.html

## Автоматична перевірка

Перше коло, цільові тести: system/tests/test_057_start.py (8) — розбір unit/порядок та виконання фактичних shell-команд із підробленими plymouth, systemctl, timeout, setpriv; shell/tests/test_057_startup_display.py (10) — байти Xcursor, socket IPC, hotplug, reload, shutdown, один watcher, готовність DSI-1. Окремо libXcursor.so.1 прочитала left_ptr/default/arrow/top_left_arrow у 24 і 48: усі 8 образів 1×1 із прозорим пікселем.
systemd-analyze 259 verify --man=no --generators=no --recursive-errors=yes із тимчасовим SYSTEMD_UNIT_PATH (нові справжні unit, 025-audio.conf, модель vendor Plymouth/getty/seatd/targets, копії GPU/soft-reboot з /bin/true замість відсутніх виконуваних файлів) — exit 0. У debug-транзакції видалено getty@tty1/start, збережено sklo-shell/start, є getty@tty2/start і plymouth-quit/start, циклів не повідомлено. Це статична перевірка моделі, не фактичних vendor unit планшета; debug містить повідомлення про відсутні необов'язкові mount/socket у моделі. На sharedbrowser sway/plymouth не встановлені, живого DRM/VT/QML під Wayland не було.

Повні набори на sharedbrowser під umask 0002/0022, ізольовані HOME і XDG: `cd system && python3 -B -m unittest discover -s tests` — 315/315 обидва (75,474 / 74,994 с); `cd shell && QT_QPA_PLATFORM=offscreen python -B -m unittest discover -s tests` — PySide6 6.8.2, наявний pyte, 741 тест під кожною маскою (186,316 / 181,549 с): 732 успішні та 9 пропущених за залежностями. Окремо під обома масками виконано 2 D-Bus (системний Python і Gio) та 7 OTP/KDBX (наявні бібліотеки), усі 9/9 успішні. Сумарне покриття 741/741 для кожної маски; падінь/QML-попереджень немає, у D-Bus є відоме PyGIDeprecationWarning GLib.unix_signal_add_full. Наявний тест 053 адаптовано тільки до явного XCURSOR_THEME/SIZE перед Squeekboard; порядок gsettings і запуск клавіатури збережені. Пакети не встановлювалися.

### Друге коло: автоматичні перевірки й приймання

Цільові сценарії: readiness без Plymouth і з ним, ненульовий код за
відсутнього DSI-1/тайм-ауту, невдалий запуск guard без deactivate,
аварійний getty і chvt лише після failed, повтори IPC та reload після
від'єднання миші, несподіваний чистий вихід sway в аудіообгортці.
systemd-analyze verify на попередній моделі графа з новим recovery — 0.
На планшеті додатково перевірити три невдалі старти (тільки зі згодою,
доступним SSH/tty2 і планом відкату), tty1 після остаточної відмови,
а також повторний запуск після reset-failed. Перший кадр та фізичний VT
не перевірені на sharedbrowser.

Друге коло, фінальний код: system 318/318 під umask 0002/0022 (88,685 / 86,605 с); shell 743 тести під кожною маскою (193,606 / 207,760 с): 734 пройшли, 9 пропущено через залежності, усі 9/9 виконано окремо (2 D-Bus + 7 OTP/KDBX). Перші два прогони shell мали по два падіння старих PTY-тестів Ctrl+C при запуску у фоновому shell. Окремо вони пройшли; повний повтор із відновленим SIGINT=SIG_DFL перед exec Python пройшов під обома масками, без зміни PTY-тестів. Ізольовані HOME/XDG, Python/PySide6 6.8.2, QT_QPA_PLATFORM=offscreen; фізичний планшет не змінено.


## 062 — нагляд за Python/QML усередині сеансу sway

Встановлюваний файл: shell/bin/shell-supervisor.py →
/opt/sklo-shell/shell/bin/shell-supervisor.py (0755). sway.conf запускає
його з попереднім argv main.py та оточенням Qt. main.py (100755 у Git)
передає байт готовності через новий успадкований pipe тільки після
першого frameSwapped Qt; окремий pipe на кожен запуск не допускає
застарілого підтвердження. Очікування першого кадру — до 12 с; вихід
дочірнього процесу (включно з кодом 0 поза зупинкою служби) або
відсутність кадру вважається збоєм. Наглядач завершує і прибирає дочірній
процес перед повторним запуском. Між спробами 1 с.

Третій збій у рухомому вікні 180 с припиняє локальні перезапуски
(після першого й другого збою — два повторні запуски) і запитує
swaymsg exit. Існуючий Restart=always / StartLimitBurst=3 /
StartLimitIntervalSec=180s рахує запуски цілого sklo-shell, не Python;
OnFailure/recovery та аварійна tty1 не змінені. Якщо збої розтягнуті
поза вікном systemd, StartLimit може не спрацювати. При SIGTERM/SIGINT
наглядач зупиняється без повторного запуску і без swaymsg exit.
062б-2: перед першим запуском Python/QML наглядач фіксує sway
один раз через AF_UNIX/SOCK_STREAM до SWAYSOCK у XDG_RUNTIME_DIR.
Перевіряються SO_PEERCRED (PID > 1, той самий UID), pidfd,
/proc/PID/comm = sway та збіг /proc/PID/cgroup із власною cgroup.
getppid не використовуємо: sway exec може мати проміжний sh
і бути перепідпорядкованим PID 1. Дескриптор закривається при
виході наглядача. Якщо IPC не відповідає (до трьох обмежених
спроб), SIGTERM надсилається тільки через підтверджений pidfd.
Після успішного IPC або SIGTERM наглядач до 5 с очікує завершення
через poll(pidfd). Якщо процес досі живий — SIGKILL через той самий
pidfd і ще до 2 с очікування. Лише підтверджене завершення дає True.
За відсутнього pidfd спроба swaymsg exit у чинному оточенні все
одно виконується, але прямі сигнали заборонені, а сам IPC не є
підтвердженням виходу. Помилка poll чи дедлайн дають False.
Наглядач продовжує локальні перезапуски зі зростанням паузи до
30 с; після згасання вікна збоїв пауза повертається до 1 с перед
наступним очікуванням. Якщо й повторний wait після kill дочірньої
оболонки перевищив 2 с, журналюємо невдачу і зараховуємо збій,
а не аварійно припиняємо наглядач. При зупинці служби нових
сигналів ескалації не надсилаємо.
Тайм-аут готовності треба перевірити на Atom і реальному Wayland:
перший frameSwapped не є гарантією фізичної видимості зображення.

### 062-2 — залишкова межа нагляду

Після першого кадру наглядач виявляє вихід/падіння процесу, але не
зависання Qt, яке лишає процес живим. 057/062 не є watchdog кадрів
або перевіркою реакції інтерфейсу. Це обмеження цього кола не змінено.

### 062б-1 — раннє завершення очікування виходу

Помічник --wait-output перевіряє MAINPID від systemd через kill(pid, 0)
на кожному проході та перед IPC. Якщо процес зник (ESRCH), повертає
False відразу після спостереження, а не чекає решту 18 с. Відсутній
або некоректний MAINPID, EPERM не доводять завершення: звичайний
дедлайн лишається. IPC, який уже триває, має власний тайм-аут;
не гарантуємо вихід за 1 с при завислому запиті IPC, zombie або
повторному використанні PID. Юніт і порядок Plymouth не змінено.


### 062б-2 — readiness FD та приймання

На вході run_qt вилучає SKLO_SHELL_READY_FD з оточення й робить
дескриптор неуспадковуваним до імпорту Qt, створення QGuiApplication,
потоків та процесів. Байт готовності, як раніше, надсилається
тільки після frameSwapped. Тести використовують реальний локальний
UNIX-сокет, безпечний дочірній процес, підставне comm і перевірку
фактичних SO_PEERCRED/cgroup/pidfd; сигнали ескалації підставні.
Інший UID/cgroup/назва чи шлях поза runtime не дають pidfd.
Окремі тести перевіряють ESRCH, другий тайм-аут reap, скидання
паузи та дескриптор до першого імпорту Qt. Реальний sway на
планшеті в цьому колі не зупиняли; приймання ще потрібне.
