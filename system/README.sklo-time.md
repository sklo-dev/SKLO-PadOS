# sklo-time — дата, час і RTC-пробудження (023)

Помічник короткочасно запускається від root на запит через Unix-сокет,
за подіями systemd і у визначений таймером момент. Оболонка працює від
`andriy` без sudo та пароля.
`0660 root:sklo-time` і `SO_PEERCRED` обмежують доступ UID `andriy`, його
основною групою/групою `sklo-time` та членством у групі за NSS. Це межа
облікового запису, а не авторизація окремої програми всередині цього UID.

## API для задачі 022

Один JSON-об'єкт UTF-8 і LF на з'єднання `/run/sklo-time.sock`, не більше
8192 байтів разом із LF, 4 с на читання. Дублікати ключів, невідомі поля,
NaN/Infinity та зайві байти в тому самому кадрі відхиляються. Одне
з'єднання — одна операція. CLI завершує напрямок запису після запиту.
Успішна зміна — `OK\n`, стан — JSON із LF, відмова — `ERR <код>\n`.

| JSON-запит | CLI |
|---|---|
| `{"op":"status"}` | `sklo-time status` |
| `{"op":"ntp","enabled":true}` | `sklo-time ntp on` (або `off`) |
| `{"op":"set-time","utc":1800000000}` | `sklo-time set-time 1800000000` |
| `{"op":"set-timezone","zone":"Europe/Berlin"}` | `sklo-time set-timezone Europe/Berlin` |
| `{"op":"timezone-auto","zone":"Europe/Berlin","location_sha256":"…"}` | `sklo-time timezone-auto Europe/Berlin SHA256` |
| `{"op":"alarms-set","alarms":[{"id":"alarm-1","utc":1800000000}]}` | `printf '%s\n' '[{"id":"alarm-1","utc":1800000000}]' \| sklo-time alarms-set` |
| `{"op":"alarms-clear"}` | `sklo-time alarms-clear` |

Усі `utc` — цілі секунди Unix UTC, не локальний час, не мілісекунди.
Ручний час: 2020-01-01…2099-12-31 включно, лише при вимкненому NTP та
RTC в UTC. `timedatectl --no-ask-password set-time @<utc>` делегує зміну
системного часу й RTC службі systemd-timedated; `set-ntp` і `set-timezone`
також делегуються. Без shell, довільних команд, CAP_SYS_TIME чи пароля.
Кожна команда має тайм-аут 5 с. Пояс — IANA-ім'я з `/usr/share/zoneinfo`,
перевіряється реальний TZif-файл у межах дерева; абсолютні шляхи, `..`,
службові `posix`, `right`, `localtime`, `posixrules` не приймаються.

Стан JSON: `ntp`, `synchronized`, `timezone`, `utc`, `rtc_utc`,
`timezone_mode` (`manual`/`location`), `location_sha256` (або null),
`location_current` (чи збігаються збережений знімок і чинний пояс),
`next_wake_utc` (найближчий майбутній бажаний момент або null),
`rtc_wake_utc` (фактичний момент RTC, зокрема проміжний, або null),
`alarms` (збережений список),
`rtc_managed` (чи було явне передавання списку). `ntp` означає увімкнену
службу, не підтвердження синхронізації. `status` не змінює RTC.

Коди CLI: 0 — успіх, 1 — відмова/аргументи/протокол, 2 — недоступний
сокет. Коди помилок: `peer`, `json`, `range`, `size`, `timeout`, `io`,
`busy`, `ntp`, `rtc`, `rtc_mode`, `rtc_conflict`, `command`, `location`, `service`,
`protocol`. При `busy` повторити з невеликою затримкою; після будь-якої
помилки зміни перечитати `status` — стан може бути частково застосований.
Журнал містить коди результату й повідомлення про стан RTC без міток
будильників, координат або ID.

## Автоматичний пояс за місцем

`/etc/geolocation` — приблизний чотирирядковий знімок від sklo-location.
Він не містить поясу; `zoneinfo` описує правила часу, а не географічні
межі. Не визначати пояс за IP, країною, найближчим містом або поточним
зміщенням UTC. Пропоноване джерело — локальна база полігонів IANA з
[Timezone Boundary Builder](https://github.com/evansiroky/timezone-boundary-builder)
через [TimezoneFinder](https://timezonefinder.readthedocs.io/en/stable/).
Вибрати повний набір ідентифікаторів, а не варіант із об'єднаними зонами
за однаковим поточним часом. Версію/ліцензію даних, залежності й пам'ять
перевірити до встановлення; нічого додатково не встановлюється тут.

Розподіл відповідальності: непривілейована оболонка/компонент місця
зчитує один знімок `/etc/geolocation`, обчислює SHA-256 його точних байтів
і визначає пояс офлайн. Якщо місце невідоме, база відсутня або похибка
може охоплювати межу зон, потрібне ручне підтвердження поясу, не здогадка.
Можна також зберігати підтверджений пояс разом із місцем. Оболонка передає
пару `zone`, `location_sha256` через `timezone-auto`. Root-помічник
перевіряє root-власність, безпечні права і формат поточного знімка
(UTF-8, чотири числа, допускаються коментарі після `#` і порожні рядки),
відповідність SHA-256 та IANA-файл; він не доводить географічної
правильності вибраного поясу. Зміна місця робить `location_current=false`;
оболонка повинна повторно визначити пояс і передати нову пару. Режим
переживає перезапуск, але до нової пари чинний пояс не змінюється.
Немає даних або застарілий SHA-256 — `ERR location`. Ручний вибір скидає
прив'язку. Немає мережевих запитів і геобази у root-службі.

## RTC і стійкість

Помічник володіє єдиним `rtc0/wakealarm` після першої явної операції зі
списком. Перед її виконанням відповідальний перевіряє, що інші служби
не програмують цей RTC (зокрема rtcwake/WakeSystem). Якщо при першому
запиті RTC вже зайнятий, помічник повертає `ERR rtc_conflict` і залишає
слот як є. Порожній список означає очищення. Після першої успішної
операції помічник фіксує перезапис стороннього значення як
`time rtc overwrite` без міток часу.
Максимум 64 унікальні ID, ASCII `[A-Za-z0-9][A-Za-z0-9_-]{0,31}`;
моменти від now+5 с до now+366 днів, у межах абсолютного діапазону вище.
Повторювані будильники та таймери обчислює оболонка. Список відсортовано
за UTC та ID. Однакові UTC дозволені.

`/var/lib/sklo/time` має режим `0700`, `state.json` і `lock` мають
`0600`. Власник усіх трьох — root. Клієнтські зміни беруть
неблокувальний ексклюзивний flock. Reconcile чекає на lock до 12 с.
`status` викликає `timedatectl` поза lock і бере спільний lock для
короткого читання списку та RTC. Файли відкриваються відносно
перевіреного дескриптора каталогу.

Mi Pad 2 повідомляє межу RTC «до місяця». Для `rtc_cmos` із полем дня
без поля місяця межа `max_date - 1` у невисокосному лютому може
становити 28 днів мінус 1 с, зокрема для відліку від 31 січня.
Помічник читає `rtc0/since_epoch` і ставить найраніший придатний UTC
зі списку або проміжне пробудження за 27 днів. Цей запас залишає
майже добу до найкоротшої межі драйвера. Відлік починається від
ранішого з двох годинників. При проміжному
пробудженні помічник пересуває цей термін або ставить час самого
будильника. У `status` порівнюйте бажаний `next_wake_utc` із
фактичним `rtc_wake_utc`. Проміжне пробудження не є сигналом для 022.

Перед зміною помічник звіряє слот та перевіряє, що ціль ще попереду
за RTC. Якщо перший момент уже минув за RTC, reconcile пробує
наступний, а прострочення в списку визначає за системним часом.
Для зміни слота записує `0`, потім цільовий UTC у
`/sys/class/rtc/rtc0/wakealarm` і зчитує результат. Після успіху
помічник атомарно зберігає список через тимчасовий файл, rename та
fsync файла й каталогу. При помилці RTC попередній список зберігається.
Після невдалого запису помічник пробує відновити попередній ще
майбутній RTC. Це охоплює порожній слот і хибне непорожнє значення,
якщо повторне читання підтверджує те саме значення. Reconcile
прибирає прострочені моменти після успішної звірки, зокрема після
стрибка часу вперед. Після сну `--resume` також враховує випередження
RTC на 1–2 с. Якщо помічник очікував найближчий будильник, слот
спорожнів і RTC уже досяг цього моменту, будильники до поточного
значення RTC вважаються спрацьованими. Це дозволяє одразу поставити
наступний RTC після раннього апаратного пробудження. Звук,
повторення й обчислення локального часу належать задачі 022.

Як і systemd-timedated, помічник відхиляє `LOCAL` у третьому рядку
`/etc/adjtime` з `ERR rtc_mode`. Відсутній файл або інший третій
рядок означають UTC.

Переставляння RTC запускають зміна списку, старт
`sklo-time-reconcile.timer`, стрибки системного часу та зміни поясу
(`OnClockChange`, `OnTimezoneChange`), початок і кінець сну.
Для спрацювання в неспанні помічник через `systemd-run --on-calendar`
створює одноразовий таймер `sklo-time-next@….timer` на три секунди
після найближчого будильника або проміжного RTC-терміну. Таймер має
`AccuracySec=1s` і `WakeSystem=no`. Однойменний екземпляр
`sklo-time-next@.service` підтягує чинний `sklo-time-reconcile.service`
через `Wants=`. При зміні терміну помічник спершу ставить новий
таймер, потім зупиняє попередній. Очищення списку зупиняє таймер,
а незмінний порожній список не потребує викликів systemd-run або
systemctl. Між подіями пам'ять займає лише запис у менеджері
systemd. Планшет будить апаратний RTC.

Помічник запускає лише фіксовані команди systemd через локальний
`AF_UNIX` системного менеджера. `PrivateNetwork=yes` залишає
доступ до сокета за файловим шляхом, а `ProtectSystem=strict`
дозволяє підключитися до нього. Кожен виклик обмежено двома
секундами. За тимчасової помилки подієва служба повторює reconcile
один раз. У разі повторної відмови її код видно в журналі.

`sklo-time-sleep.service` виконує reconcile перед `sleep.target`.
Префікс `-` в `ExecStart` дозволяє юніту залишатися активним
після коду помилки помічника. Завдяки `RemainAfterExit` та
`StopWhenUnneeded` після сну виконується `ExecStop` з повторним
reconcile. Перед автосном оболонка або `sklo-powerkey` має відкласти
сон, якщо до найближчого майбутнього `next_wake_utc` або
`rtc_wake_utc` залишилося менше 15 с. Цей запас враховує підготовку
до s2idle, зокрема хук xHCI. Фізичне пробудження та точність RTC
потребують перевірки на Mi Pad 2.

## Встановлення — лише після окремого дозволу

З репозиторію в потрібній версії, від root; перед зміною зафіксувати
наявний RTC alarm, налаштування часу/поясу/NTP, групи та резервні копії
наявних однойменних файлів. Потрібні Python 3, `systemd-run`,
`rtc0/wakealarm`, `rtc0/since_epoch` і RTC в UTC, відведений
помічнику. Команди виконуються з кореня репозиторію.

Для оновлення з версії після першої рецензії зупинити попередній
помічник очікування перед заміною файлів. Старий сокет видалить FIFO
при зупинці. Каталог стану й список будильників зберігаються.

```sh
systemctl disable --now sklo-time-reconcile.timer sklo-time-sleep.service sklo-time.socket sklo-time-deadline.socket
systemctl stop sklo-time-reconcile.service sklo-time-deadline.service
rm -f -- /etc/systemd/system/sklo-time-deadline.socket /etc/systemd/system/sklo-time-deadline.service
```

```sh
install -o root -g root -m 0755 system/usr/local/sbin/sklo-time-helper /usr/local/sbin/
install -o root -g root -m 0755 system/usr/local/bin/sklo-time /usr/local/bin/
install -o root -g root -m 0644 system/usr/lib/sysusers.d/sklo-time.conf /usr/lib/sysusers.d/
install -o root -g root -m 0644 \
  system/etc/systemd/system/sklo-time.socket \
  system/etc/systemd/system/sklo-time@.service \
  system/etc/systemd/system/sklo-time-reconcile.timer \
  system/etc/systemd/system/sklo-time-reconcile.service \
  system/etc/systemd/system/sklo-time-sleep.service \
  system/etc/systemd/system/sklo-time-next@.service \
  /etc/systemd/system/
systemd-sysusers /usr/lib/sysusers.d/sklo-time.conf
usermod -aG sklo-time andriy
systemctl daemon-reload
systemctl enable sklo-time-sleep.service
systemctl enable --now sklo-time.socket sklo-time-reconcile.timer
```

Перезапустити сеанс `andriy`, щоб отримати групу. Перевірити `id`,
`ls -l /run/sklo-time.sock`, `sklo-time status`, журнал юнітів і
`systemd-analyze verify` нових юнітів. Під іншим UID без групи доступ
має бути відхилено. Перевірити відмову ручного часу при NTP=on,
неприпустимий пояс і відсутнє місце. Реальні зміни часу і поясу —
лише за окремим дозволом, із поверненням початкових значень.

Для живого тесту за дозволом: передати два моменти UTC у майбутньому
(наприклад через 2 і 4 хв), звірити `status` і readback RTC; дозволити
`s2idle`, перевірити фізичне пробудження в перший момент, після нього
другий RTC alarm; повторити сон і перевірити друге пробудження. Окремо
перевірити перезавантаження з майбутнім будильником, сценарій спрацювання
під час неспання, RTC-термін для будильника далі ніж за 27 днів,
ручний стрибок часу й NTP. Після тесту очистити список,
перевірити порожній RTC. Не перевірено ці сценарії на реальному планшеті.

## Відкат

Виконувати від root у стані неспання. Спочатку зупинити автоматичне
переставляння та, якщо RTC передано цьому помічнику, очистити список
через клієнта, поки працює сокет.

```sh
systemctl disable --now sklo-time-reconcile.timer sklo-time-sleep.service
systemctl stop sklo-time-reconcile.service
runuser -u andriy -- sklo-time alarms-clear
cat /sys/class/rtc/rtc0/wakealarm
```

Потім зупинити сокет, окремі клієнтські екземпляри й наявні
одноразові таймери та їхні служби.

```sh
systemctl disable --now sklo-time.socket
systemctl list-units --all --type=service --plain --no-legend --full |
  awk '$1 ~ /^sklo-time@.+\.service$/ { print $1 }' |
  while IFS= read -r unit; do systemctl stop "$unit"; done
systemctl list-units --all --type=timer,service --plain --no-legend --full |
  awk '$1 ~ /^sklo-time-next@[0-9]+-[0-9a-f]+\.(timer|service)$/ { print $1 }' |
  while IFS= read -r unit; do systemctl stop "$unit"; done
systemctl stop sklo-time-reconcile.service
```

Якщо клієнт не зміг очистити RTC і підтверджено, що слот належить
помічнику, очистити його безпосередньо від root після зупинки служб.
Порожній вивід `cat` підтверджує очищення.

```sh
printf '0\n' > /sys/class/rtc/rtc0/wakealarm
cat /sys/class/rtc/rtc0/wakealarm
```

Для чистої установки прибрати перелічені файли та групу, створені
під час установки. Якщо файли вже існували, відновити їхні резервні
копії. `/var/lib/sklo/time` зберегти для аналізу. Перед поверненням
старої версії помічника відновити сумісну резервну копію стану.
Пряме очищення RTC залишає збережений список на диску.

```sh
rm -f -- /usr/local/sbin/sklo-time-helper /usr/local/bin/sklo-time \
  /usr/lib/sysusers.d/sklo-time.conf \
  /etc/systemd/system/sklo-time.socket \
  /etc/systemd/system/sklo-time@.service \
  /etc/systemd/system/sklo-time-reconcile.timer \
  /etc/systemd/system/sklo-time-reconcile.service \
  /etc/systemd/system/sklo-time-sleep.service \
  /etc/systemd/system/sklo-time-next@.service
gpasswd -d andriy sklo-time
groupdel sklo-time
systemctl daemon-reload
```

Якщо членство чи група існували до встановлення, зберегти їх.
Перезапустити сеанс `andriy`. Відновити попередні NTP, пояс і RTC alarm
за записаними значеннями й окремим дозволом.

Довідки: [timedatectl](https://www.freedesktop.org/software/systemd/man/257/timedatectl.html),
[systemd.time](https://www.freedesktop.org/software/systemd/man/257/systemd.time.html),
[systemd.special — sleep.target](https://www.freedesktop.org/software/systemd/man/257/systemd.special.html),
[systemd.timer](https://www.freedesktop.org/software/systemd/man/257/systemd.timer.html),
[RTC sysfs](https://www.kernel.org/doc/Documentation/ABI/testing/sysfs-class-rtc).
