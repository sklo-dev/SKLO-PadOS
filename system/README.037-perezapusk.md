# 037 — м’який перезапуск SKLO Pad OS

Статус: кандидат для приймання. База: 7b8cdc851943068f531ff41e1172a13b5e50876c. Не встановлено на планшеті. Нових пакетів немає.

## 1. Дії та межі

- `sklo-power power reboot` → `/usr/bin/systemctl soft-reboot`. Це звичайне «Перезапустити».
- `sklo-power power reboot-full` → повний `systemctl reboot` із фіксованими змінними `SYSTEMCTL_SKIP_AUTO_SOFT_REBOOT=1` і `SYSTEMCTL_SKIP_AUTO_KEXEC=1`. Помічник передає їх через /usr/bin/env, бо наявний execute() очищує середовище.
- `poweroff` не змінено. `reboot-kernel ID` і `firmware` використовують повний перезапуск зі штатним підготуванням та наявним відкатом невдалого запиту. Немає нових прав сокета, команд від користувача у shell або зміни дозволених ідентифікаторів ядра.
- М’який перезапуск відхиляється, якщо існує /run/nextroot (навіть символьне посилання): не підміняємо кореневу ФС. При помилці soft-reboot немає автоматичного повного перезапуску.
- Відповідь OK, як раніше, означає прийняття запиту, не успішне завершення перезапуску; помилки команди записуються в журнал.

## 2. i915

Обидва режими systemd 257 зупиняють звичайні служби через shutdown.target. Сам факт ExecStop нічого не каже про вид перезапуску. Новий hook запитує список завдань PID 1 через systemctl list-jobs (root, приватне з’єднання з менеджером; не залежить від живого системного D-Bus). Позитивна умова — рівно одне завдання start у стані waiting/running для reboot.target, poweroff.target, halt.target або kexec.target, без завдання soft-reboot.target чи systemd-soft-reboot.service та без пошкодженого формату. Порожній список, таймаут, помилка, неоднозначність або звичайна зупинка служби означають «залишити i915 прив’язаним».

Перед записом unbind повторно перевіряється список завдань. Старий bounded DRM wait до 5 с (+1 с на завершення) збережено. Два запити менеджера мають timeout 2 с (+1 с); це вкладається в TimeoutStopSec=20 за умови відсутності зависання ядрового I/O. Before=shutdown.target додано явно; попередній порядок відносно sklo-shell.service і seatd.service збережено. Завдання кінцевої цілі очікує завершення shutdown.target. systemctl стартує відповідні цілі з replace-irreversibly. Перевірка списку та запис sysfs не є атомарною операцією; поведінку реального PID 1 ще треба перевірити. Якщо під час справжнього poweroff/reboot не вдасться однозначно підтвердити ціль, hook не виконає старий обхід DSI-зависання: це свідомий пріоритет збереження графіки при soft-reboot, а не гарантія безпечного апаратного вимкнення.

## 3. Інтерфейс

Повсякденне меню: «Перезапустити», «Вимкнути», як раніше. У Налаштування → Живлення → Вимкнення доступні ці дві дії та «Додатково». Додатково: повний перезапуск, разове інше ядро, UEFI; попередження про відомий ризик після сну та спосіб аварійного відновлення, наданий керівником; підтвердження кожної дії. Модель перевіряє дозволені дії для конкретної сторінки та повторно перевіряє сторінку/дію при підтвердженні. У консолі кнопки живлення вилучено старі GRUB/інші варіанти перезапуску; графічний шлях залишився через оболонку, консольний reboot викликає soft-reboot напряму з перевіркою nextroot і без fallback. Інші консольні функції збережені. Обмеження додаткових дій є правилом інтерфейсу, не новою межею привілеїв: авторизований CLI може явно викликати повну дію.

## 4. Служби

Перевірено файли базової версії. Змінювати інші служби без даних з планшета не потрібно.
- sklo-shell.service: у репозиторії є drop-in 025 (dbus-run-session, audio-session.py, KillMode=control-group), але фактичний базовий юніт треба прочитати на планшеті. RuntimeDirectory /run/sklo-shell має очищатися при зупинці (перевірити RuntimeDirectoryPreserve); перевірити відсутність старих сокетів та процесів. PipeWire/WirePlumber/pulse повинні зупинитися разом зі своїм сеансом і запуститися з новим.
- seatd: повний встановлений юніт відсутній у базовій версії. Перевірити його фактичний порядок, завершення процесів, закриття DRM fd, відновлення VT та DRM master. Не вивантажуємо модулі.
- sklo-powerkey: звичайна служба Restart=always, залежить від завантаження модулів і logind; перевірити повторне відкриття input devices та відсутність застарілих прапорців меню.
- sklo-charge: штатний ExecStopPost дозволяє заряд, служба стартує знову; перевірити режим зарядки та його збереження. sklo-battery-guard.timer: OnBootSec=2min / OnUnitActiveSec=1min; ядровий відлік часу не обнуляється, перевірити новий запуск таймера, аварійний захист не змінено.
- sklo-power.socket: RemoveOnStop=yes; request.lock у приватному RuntimeDirectoryPreserve=yes, блокування знімається при завершенні процесу. Перевірити повторне відкриття сокета та status. sklo-location: штатна сокетна активація; перевірити запити після перезапуску.
- sklo-time: за дорученням встановлено, але відповідні файли не знайдено у базовому дереві 7b8cdc8. Перевірити встановлені юніти, сокет, reconcile та стан RTC; не змінювати час або будильники для перевірки.
- NetworkManager, Bluetooth: системні служби Debian, їхні встановлені юніти не перевірені. Перевірити повторне підключення Wi-Fi, Bluetooth і відсутність старих D-Bus з’єднань. Збережені профілі не змінюються.

М’який перезапуск не обнуляє стан ядра/драйверів, ядровий uptime, boot_id та весь /run; він не усуває зависання ядра або всі витоки ядрової пам’яті. Особливі служби можуть переживати soft-reboot за правилами systemd. Не гарантуємо 15–20 с чи відсутність зависання: це вимірюється на планшеті.

## 5. Тести

Запуск повних наборів у робочій копії:
```sh
cd shell && QT_QPA_PLATFORM=offscreen python -B -m unittest discover -s tests
# з кореня репозиторію:
cd system && python -B -m unittest discover -s tests
```

Виконано в хмарі Debian 13, systemd 257.9, Python 3.13.5, непривілейований користувач, без доступу до планшета:
- 18/18 тестів test_gpu_release.py (реальний sh-hook, синтетичні sysfs/proc/dev та підставний systemctl). Точні Git blobs звірено. Три локальні мутації (без заборони soft, без позитивного підтвердження hard, без повторної перевірки) виявлені тестами. Мутації не комітяться.
- 4/4 окремих локальних тестів PowerModel на точному blob: дозволені сторінки, підготовка/скасування/підтвердження всіх дій, очищення неправильного вибору, відсутність повтору після помилки. Виклики CLI замінено mock.
- Адаптовано репозиторні тести helper, powerkey, settings model, settings QML, desktop QML. Повні набори не запущені: у хмарі немає повної локальної робочої копії та PySide6. Тести цих файлів, реальна транзакція PID 1, sandbox helper і QML залишилися неперевіреними. Фактичних вимкнень, reboot або записів у реальний sysfs не виконано.

## 6. Приймання, встановлення та відкат (тільки за окремим дозволом)

Перед встановленням: незалежно переглянути зміни й прогнати повні тести з PySide6 6.8.2. Зберегти фактичні встановлені файли, їх права й SHA-256, чинні юніти. Оновлювати узгодженим комплектом: спочатку новий GPU hook та юніт, потім helper/CLI/powerkey/оболонку. Не викликати power actions у проміжному стані: старий helper трактує reboot як апаратний, а старий GPU hook може відв’язати i915 при soft-reboot. Не зупиняти або перезапускати старий GPU release service (його ExecStop відв’язує драйвер). Штатний daemon-reload після заміни юніта, без запуску power action; перевірити активність oneshot і фактичний порядок. Усе це — план, не виконана дія.

Перевірки тільки для читання до тесту:
```sh
systemctl --version
systemctl cat soft-reboot.target systemd-soft-reboot.service sklo-gpu-release.service sklo-shell.service seatd.service
systemctl show sklo-shell.service -p RuntimeDirectory -p RuntimeDirectoryPreserve -p KillMode
test ! -e /run/nextroot && test ! -L /run/nextroot
cat /proc/sys/kernel/random/boot_id
cat /proc/uptime
uname -r
systemctl show sklo-shell.service seatd.service NetworkManager.service bluetooth.service -p MainPID -p ActiveState
ls -ld /sys/bus/pci/drivers/i915/0000:00:02.0
```

Зберегти результати, закрити незбережені документи, забезпечити фізичний доступ та живлення. Лише після окремого дозволу людини виконати звичайне «Перезапустити» спочатку без попереднього глибокого сну, далі — окремий тест після підтвердженого S0I3. Виміряти тривалість до робочого дому, перевірити незмінність boot_id/версії ядра і неперервність uptime, нові процеси служб, i915 прив’язаний, сенсор/екран/seatd, Wi-Fi, звук, Bluetooth, заряд, час та розклад будильників. Перевірити journalctl -b -u sklo-gpu-release (очікується keeping i915 attached, не unbinding i915). Звірити, що меню не містить планових дій поза «Додатково». Не випробовувати навмисно відоме зависання апаратного reboot після сну. Повний reboot/інше ядро/UEFI — окрема планова процедура з дозволом і підготовленим відновленням; аварійне утримання кнопок не гарантує відсутності втрати незбережених даних.

Відкат: повернути погоджений комплект з резервної копії (база 7b8cdc8), спочатку припинити використання меню/CLI живлення на час робіт; не залишати soft-reboot helper з попереднім GPU hook. Не зупиняти старий oneshot; daemon-reload та перевірка узгодженості файлів. Перезапуск служб/планшета — лише за окремим дозволом. Дані користувача не видаляти.

## Джерела, перевірено 09.12.2026

- [systemd 257: soft-reboot.service](https://www.freedesktop.org/software/systemd/man/257/systemd-soft-reboot.service.html) — userspace-only, збереження ядра, особливості /run та служб.
- [systemd 257: special units](https://www.freedesktop.org/software/systemd/man/257/systemd.special.html), [unit](https://www.freedesktop.org/software/systemd/man/257/systemd.unit.html) — порядок зупинки, залежності та цілі.
- [v257: soft-reboot.target](https://github.com/systemd/systemd/blob/v257/units/soft-reboot.target), [systemd-soft-reboot.service](https://github.com/systemd/systemd/blob/v257/units/systemd-soft-reboot.service), [systemd-reboot.service](https://github.com/systemd/systemd/blob/v257/units/systemd-reboot.service) — фактична послідовність через shutdown.target/umount.target/final.target.
- [v257: systemctl-list-jobs.c](https://github.com/systemd/systemd/blob/v257/src/systemctl/systemctl-list-jobs.c), [bus-util.c](https://github.com/systemd/systemd/blob/v257/src/shared/bus-util.c) — ListJobs, BUS_MANAGER, приватне з'єднання root.
- [v257: systemctl-logind.c](https://github.com/systemd/systemd/blob/v257/src/systemctl/systemctl-logind.c), [systemctl-start-unit.c](https://github.com/systemd/systemd/blob/v257/src/systemctl/systemctl-start-unit.c), [logind-dbus.c](https://github.com/systemd/systemd/blob/v257/src/login/logind-dbus.c) — явна дія soft-reboot, автоматичні kexec/nextroot, replace-irreversibly.
- Базовий код SKLO Pad OS 7b8cdc8 та дані про зависання CP1, надані у дорученні; останні не перевірялися на пристрої виконавцем.
