# 049 — Друк і сканування: системна частина

12.12.2026. Debian 13; Canon PIXMA TS3100 series (принтер і сканер зі скла) та Epson ET-1810 Series (принтер), лише довірена домашня Wi-Fi, без драйверів виробника й хмар. IP не закріплені.

## Рішення

Тимчасові черги CUPS 2.4 (DNS-SD, IPP Everywhere), без lpadmin, cups-browsed, статичних IP і привілейованого помічника створення черг. Chrome використовує стандартний CUPS API. Оголошення _ipps._tcp саме по собі не доводить IPP Everywhere: особливо Epson потребує живої перевірки. Якщо тимчасова черга чи Chrome не працюють, це блокер приймання; окремо дослідити постійну lpadmin -m everywhere з перевіреним .local URI, потім driverless:<URI>; printer-driver-escpr — лише запасний варіант із окремим рішенням.

sklo-print-config — чисте перетворення stdin→stdout, не торкається системи. Зберігає штатні Location/Policy, відхиляє неоднозначні include/нестандартні Allow; замінює глобальні Listen/Port/SSLListen/SSLPort (без урахування регістру) та потрібні параметри. cups.socket.d/049-local.conf скидає штатні ListenStream та задає Unix socket і loopback TCP. Browsing Off, WebInterface No, DefaultShared No, IdleExitTimeout 60, PreserveJobFiles No, PreserveJobHistory 86400, LogLevel warn, вимкнений page log. Без saned; shell викликає scanimage безпосередньо. Не змінюємо Chrome, avahi, NSS, існуючі мережеві правила.

## План встановлення (виконує власник/керівний чат, не цей агент)

1. До змін — знімок системи та резервна копія. Створити нову приватну теку /root/sklo049-before (0700), не перезаписувати стару. Зберегти результат dpkg-query -W (пакунки, версії, статус), apt-mark showmanual, apt-mark showauto. Зберегти systemctl is-enabled, is-active та cat для cups.service, cups.socket, cups.path, cups-browsed.service, avahi-daemon.service, saned.socket/service, ipp-usb.service; копії з власниками/режимами /etc/cups, /etc/sane.d, /etc/systemd/system/cups.socket.d, cups.service.d, cups.path.d, якщо існують. Якщо інші користувачі CUPS чи незавершені завдання — окреме узгодження. Перевірити mDNS у /etc/nsswitch.conf, нічого не змінювати автоматично.
   Окремо зафіксувати **обидва** шари масок до APT, навіть якщо
   постійна маска приховує runtime-маску. Як адміністратор, у вже створеній
   приватній теці резервної копії (новий файл, не перезаписувати):

   ```sh
   (umask 077; set -C; {
       for unit in cups.service cups.socket cups.path; do
           for scope in /etc/systemd/system /run/systemd/system; do
               path="$scope/$unit"
               if [ -L "$path" ] && [ "$(readlink -f -- "$path")" = /dev/null ]; then
                   printf '%s %s masked\n' "$scope" "$unit"
               else
                   printf '%s %s not-masked\n' "$scope" "$unit"
               fi
           done
       done
   } > /root/sklo049-before/cups-masks.before)
   ```

   Звірити всі шість рядків зі станом systemctl і копіями юнітів; якщо
   шлях неоднозначний або перевірка неуспішна, зупинитися. Попередні
   постійні й runtime-маски лишаються. Якщо вони перешкоджають прийманню —
   окремий дозвіл власника, а не автоматичне unmask.

2. Перевірити місце і APT-симуляцію (звичайний користувач):

```sh
df -h /
apt-get -s install --no-install-recommends cups cups-client cups-ipp-utils avahi-daemon libnss-mdns sane-airscan sane-utils img2pdf
```

Перевірити відсутність видалень, неочікуваних оновлень, cups-browsed, colord, ipp-usb та зайвих драйверів. 60–80 МБ — початковий бюджет, не вимірювання; перерахувати для img2pdf (кандидат на планшеті 0.6.1-1, за дорученням; залежність python3-img2pdf). apt-get -s показує склад транзакції, але не на всіх версіях підсумок Installed-Size; додатково перевірити apt-get --assume-no install --no-install-recommends з тим самим списком і суму Installed-Size нових пакетів. Перевищення погодити до встановлення.

3. Після окремого дозволу людини встановити саме перелік із пункту 2 через APT з --no-install-recommends. Не встановлювати рекомендовані чи запасні драйвери. Перед встановленням погоджено зупинити наявні CUPS units і створити runtime-маску тільки для кожного unit, який не мав її у cups-masks.before (systemctl mask --runtime "$unit", по одному), окремим списком зафіксувати успішно додані 049 маски у cups-masks.added; перевірити всі три ефективні маски. Якщо вже наявна постійна маска, не замінювати її й не додавати зайвої runtime-маски. Якщо маску не вдалося встановити, APT не запускати. Після встановлення залишити маски до перевірки конфігу; при помилці відновити попередні конфіги й маски за резервною копією, не запускати cupsd зі старим неперевіреним конфігом. Перевірити command -v lp lpstat cancel ippfind ipptool scanimage img2pdf pdfinfo. pdfinfo — транзитивна залежність cups-filters (poppler-utils); QtPdf не потрібен.
4. Як адміністратор, зупинити cups.path, cups.socket, cups.service. Скопіювати початковий /etc/cups/cupsd.conf у /root/sklo049-before/cupsd.conf.after-install з атрибутами. З прийнятого checkout запустити Python 3 на system/usr/local/sbin/sklo-print-config, подавши /etc/cups/cupsd.conf через stdin, записавши stdout у /root/sklo049-before/cupsd.conf.new з umask 0077. Ненульовий код — зупинитися. Перевірити новий файл не на місці в /root: cupsd -t скидає права до користувача lp і /root не прочитає (помилка пробного встановлення 12.12.2026). Скопіювати його в тимчасову теку /run/sklo049-t/new/cupsd.conf (тека 0755, файл 0644, root:root; секретів cupsd.conf не містить) і перевірити командою /usr/sbin/cupsd -t -c /run/sklo049-t/new/cupsd.conf; перед копіюванням на місце звірити cmp, що перевірено саме цей файл. Тільки за успіху скопіювати вміст поверх існуючого /etc/cups/cupsd.conf, зберегти власника та режим. Встановити system/etc/systemd/system/cups.socket.d/049-local.conf у /etc/systemd/system/cups.socket.d/049-local.conf (root:root, 0644). Виконати daemon-reload. Зняти лише runtime-маски зі звіреного cups-masks.added, яких у відповідному шарі cups-masks.before не було: для кожної з переліку cups.service/cups.socket/cups.path окремо виконати systemctl unmask --runtime "$unit". Не виконувати загальний unmask усіх трьох. Перед запуском ще раз перевірити обидва шари; якщо початкові маски заважають, зупинитися до окремого рішення власника. Вимкнути автозапуск cups.service і cups.path та зупинити їх, увімкнути й запустити тільки cups.socket. Перевірити, що vendor Also= не вимкнув потрібний socket. Avahi має працювати. Не запускати saned і ipp-usb; якщо вони раніше активні, не вимикати чужі служби без рішення людини, це блокер. Не змінювати існуючі черги без погодження.
5. Перевірити systemctl is-enabled cups.socket cups.service cups.path; systemctl status cups.socket; ss -ltn та ss -lx. Лише localhost/127.0.0.1/::1:631 і /run/cups/cups.sock; жодного зовнішнього listen (також після першої активації cupsd через socket, повторити ss -ltn), спільних постійних черг чи стороннього cups-browsed. Зберегти аналогічний список пакетів після встановлення (порівняння для відкату). Збірку shell встановлювати стандартною процедурою SKLO, з резервною копією /opt/sklo-shell, включно з новими .test, sane049, QML, Python та SVG. Не змінювати права shell.json.

## Живе приймання

- Як звичайний користувач: lpstat -l -e; ippfind _ipps._tcp.local. -T 3 --ls; перевірити точні URI і назви обох моделей. SANE_CONFIG_DIR має вказувати на sane049 поруч із print_backend.py; scanimage -L, scanimage -d 'точне ім’я з -L' --help. Перевірити, що /etc/sane.d/airscan.conf і airscan.d не містять сторонніх статичних адрес: sane-airscan може читати також системний конфіг після SANE_CONFIG_DIR. Не включати мережевий saned.
- Перевірити IPP-атрибути моделі, колір, media, printer-state/reasons, marker-levels. Невідомий рівень — не нуль. Пробний друк PDF, PNG, JPEG, нотатки, A4/Letter якщо підтримано, дуплекс 2 і 5 сторінок; за окремим рішенням перезапустити принтер і повторити discovery після нового IP. Перевірити скасування. Скан 150/300/600 dpi, JPEG/PDF, дві сторінки, скасування і повторний скан; стежити за ОЗП і місцем.
- Chrome: відкрити невинну локальну тестову сторінку, Ctrl+P, «Більше принтерів»/«Усі принтери»; обидва мають бути доступні через CUPS. Надрукувати один тестовий аркуш із кожного. Chrome не змінюється. Якщо потрібна постійна черга — не вважати 049 прийнятим до вирішення. Перевірити холодний старт CUPS: спершу закрити Chrome/діалоги друку, дочекатися завершення завдань, 70 с без lpstat/інших CUPS клієнтів, pgrep -x cupsd (очікується порожньо, код 1), systemctl is-active cups.socket (active); знову Ctrl+P. «0 МБ» означає відсутній процес cupsd, не нульова пам’ять avahi, ядра чи сторінкового кешу. IdleExitTimeout залежить від фактичного запуску cupsd за запитом, активних завдань і клієнтів; виміряти на планшеті.
- IPPS: libcups за типовою політикою може використовувати trust on first use (TOFU) для самопідписаних сертифікатів; фактична політика Debian і сховище довіри користувача/служби потребують перевірки. Не послаблювати глобальні TrustOnFirstUse/ValidateCerts/AllowAnyRoot. Якщо сертифікат не прийнято чи змінився, зупинити друк, звірити ідентичність і відбиток із довіреним джерелом/пристроєм; окреме погодження для виправлення довіри. Не видаляти сховище довіри навмання. .local, модель і DNS-SD не є криптографічним підтвердженням власника: лише довірена домашня LAN. Не друкувати в гостьовій/чужій мережі. eSCL може використовувати HTTP у LAN, перевірити HTTPS у реального Canon.

## Повний відкат

1. Закрити діалоги/оболонку, перевірити черги, погоджено завершити або скасувати лише власні завдання. Зупинити cups.path/socket/service. Відкотити shell до попереднього погодженого коміту штатним способом; збережені скани не видаляти.
2. Відновити резервну копію конфігурації, якщо існувала до встановлення (або після встановлення — якщо лишаємо пакунки). Видалити тільки створений 049-local.conf, якщо його не було; якщо був — відновити саме його. Порівняти копії /etc/cups та /etc/sane.d, не перезаписувати пізніші чужі зміни, не видаляти інші drop-in. Виконати daemon-reload. Відновити попередні enable/disable/mask і active/inactive за записом units, включно з cups.path/socket/service та avahi; не вмикати служби, яких раніше не було. Не змінювати Chrome.
3. Якщо пакунки до 049 були відсутні, з порівняння pre/post скласти точний перелік лише нових пакетів. Симуляція APT purge тільки цього списку; перевірити з власником відсутність видалення попередніх пакетів; лише потім погоджене видалення. Не використовувати сліпий autoremove, не вилучати avahi/libnss-mdns або інші попередні пакети. Якщо APT оновив попередні пакети, відновити за знімком або погодженим окремим планом, а не навмання знижувати версії. Відновити APT manual/auto для змінених попередніх пакетів за baseline. Перевірити мережу та інші функції планшета. Невикористаний приватний кеш ~/.cache/sklo-shell/print049 можна видалити лише після зупинки shell, перевірки вмісту й дозволу; файли у Pictures/Скани лишаються.

## Документація

- CUPS cupsd.conf(5), lpstat(1), lpadmin(8), ippfind(1), ipptool(1), client.conf(5): https://openprinting.github.io/cups/doc/ та https://manpages.debian.org/trixie/cups-client/lpstat.1.en.html
- Debian 13 cups-filters: https://packages.debian.org/trixie/cups-filters
- SANE AirScan: https://manpages.debian.org/trixie/sane-airscan/sane-airscan.5.en.html

На sharedbrowser CUPS, SANE, pdfinfo та принтери відсутні; системні тести перевіряють чистий трансформатор/локальний socket, не реальну активацію. План не запускався, пакунків не встановлено.

## 049-2: межі встановлення

Якщо APT або перевірка cupsd -t неуспішні, не знімати захисні runtime-маски до відновлення погодженого конфігу. Якщо перевірка ss після активації показує зовнішній listener, зупинити units, відновити тільки захисні runtime-маски 049, не змінюючи початкових масок; відновити стан із резервної копії за розділом відкату. Не виконувати встановлення в межах розробки.

## 049-3 — приймання тимчасових черг

Якщо lpstat -v не має URI тимчасової черги, оболонка може використати
однозначний четвертий стовпець lpstat -l -e (network/temporary) з тими
самими IPPS/DNS-SD/TXT UUID та ipptool перевірками. Безпосередньо перед
lp маршрут перечитується; невідома форма або зміна URI не допускає друк.
Формат саме Debian 13/CUPS 2.4 ще підтвердити наживо для обох принтерів.
