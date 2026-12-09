# 035 — компактна смуга стану та переходи годинника

База 3085cba. Кандидат на приймання, не встановлено. Лише shell/, без нових пакетів. Не змінює формат status.json.

## 1–2. Розкладка й батарея
StatusBar.qml: правий Row, край 12 pt від правого краю, інтервал 4 pt, приховані дочірні елементи не резервують місця. Загальна зона жесту на всю смугу лишається 768×30 pt; значки не окремі сенсорні кнопки. Максимум два BT-пристрої, обмежені ширини чисел і частоти, щоб не перекривати центральний годинник. Перевірити фактичну геометрію зі шрифтом Liberation Sans.

Battery.qml: корпус 46×25,2 pt, заливка за попереднім правилом, 12 pt число без знака % всередині, друга копія тексту обрізана до заливки для контрасту обох тем. Заряджання: число зміщене ліворуч, блискавка праворуч; коли число приховане — блискавка по центру. Підключене живлення без заряджання: корпус та зелена заливка, а не окремий значок вилки. Невідомий стан — ? (якщо число ввімкнено). Доступна назва містить %. Рівні low/critical збережені.

## 3. Bluetooth
Із уже наявного GetManagedObjects читаємо Device1.Connected і Adapter, Adapter1.Powered та Battery1.Percentage на тому самому об'єкті. Відбираємо лише підключені до увімкнених адаптерів при стані on. Appearance (Bluetooth SIG Assigned Numbers) має пріоритет, потім відомий freedesktop Icon, потім Class (major/minor), інакше загальний пристрій. Не вгадуємо за назвою чи брендом. Дев'ять власних монохромних форм: earbuds, headset, headphones, neckband, speaker, keyboard, mouse, phone, other. Дві теми; порядок стабільний за D-Bus object path. Відображаємо перші два, решту +N (понад 99 — +99+, повне число в Accessible.name). Заряд лише ціле 0–100; відсутній/некоректний — без числа. Не обіцяємо окремих батарей лівого/правого навушників. Якщо немає підключених — старий BT on/off/?; absent — прихований.
Старий BluetoothReader і сигнал bluetooth(str) збережено для сумісності; додаємо bluetoothDetails(dict), читання при зміні властивостей/інтерфейсів та повторно раз на 30 с. D-Bus запити поза GUI, timeout 4 с. Немає активного пошуку пристроїв.

## 4. Wi-Fi
У тому самому фоновому потоці окремий GioAdapter без watcher, кожні 15 с, обмеження 3 с, до 16 пристроїв і 32 AP. Читаємо NM GetDevices, DeviceType=2, ActiveAccessPoint, Frequency (MHz), Ssid (сирі байти), GetAllAccessPoints, LastSeen (CLOCK_BOOTTIME seconds). Не викликаємо RequestScan, не вмикаємо радіо, не читаємо паролі. Підпис 2,4 або 5 (також 6 для відомої частоти 6 ГГц). Якщо той самий непорожній SSID видно на іншому з діапазонів 2,4/5 і LastSeen не старіше 120 с — простий значок. Це лише позитивна ознака доступності обох діапазонів, не доказ можливостей конкретного роутера; різні точки з однаковим SSID можливі. Різні SSID не об'єднуємо. Відсутність другої точки означає тільки «не видно». LastSeen=-1/майбутнє/застарілий не враховуємо. Якщо D-Bus не відповів, AP зник під час читання або частота невідома — без підпису. Може відставати до наступного читання; системний стан Wi-Fi і дуги лишаються з наявного sources.py. Не робимо додаткових активних сканувань. Навантаження на Atom і NM ще не виміряне.

## 5. Гучність
SoundGlyph.qml спільний для смуги та VolumePopup. Нуль/mute — status-muted; 1–5 — status-sound-low; 6–10 — status-sound-medium; 11–16 — status-sound (приблизно рівні третини існуючої шкали). Невідома гучність не показується в смузі. Старий індикатор рівня у popup збережено, значок додано вище нього; два нових SVG на тему.

## 6. Годинник
Main.qml: clockCompact від фактичного стану workspace, presentedScreen, shadeOpen, switcherOpen і power menu. Timer 0 об'єднує синхронні зміни; на старті без анімації, дубль кінцевого стану не змінює scale. Коли залишаємо домашній workspace, одразу підготовляємо малий endpoint; повернення запускає 180 мс InOutQuad лише на домашній поверхні. Окрема Surface.qml для зовнішнього вікна зберігає статичний малий годинник, як раніше. Не затримуємо перемикання sway для анімації, тому при виході в зовнішнє вікно немає гарантованої видимої повної анімації згортання; під час відкриття шторки її поверхня може закрити частину анімації. Це обмеження першої версії; потрібне реальне приймання 036. Apps-анімація незалежна, як раніше. Workspace сигнал підключено навіть у fallback без layer-shell. home_arrived зберігає штатний goHome, не створюємо нових подій IPC. Швидкі послідовності, реальний момент появи поверхні та відсутність ривків не підтверджені.

## 7. Тести й знімки
```sh
cd shell
QT_QPA_PLATFORM=offscreen python -B -m unittest discover -s tests
```
Ізольовані 5 тестів test_status_details.py пройшли локально, хеші відповідають GitHub. Додано test_status_qml.py: 16 комбінацій видимості, три розміри viewport, 9 типів, +N, Wi-Fi, гучність, батарея 0–100, день/ніч, кінцеві стани годинника при apps/settings/program (стан програми синтетичний), shade/workspace, дубль goHome, QML warnings. Оновлено старі перевірки геометрії, батареї, artwork, часу анімації, доступу до muted. Не запускалися: повний checkout/PySide6 6.8.2 відсутні в хмарі. Не стверджуємо успішний QML-прогін або реальні рендери. Для звичайних PNG через CLI у середовищі зі штатним Qt, не на планшеті без дозволу:
```sh
cd shell
tmp=$(mktemp -d)
mkdir -p "$tmp/sys/class/power_supply/tablet"
printf Battery > "$tmp/sys/class/power_supply/tablet/type"
printf System > "$tmp/sys/class/power_supply/tablet/scope"
printf 97 > "$tmp/sys/class/power_supply/tablet/capacity"
printf Charging > "$tmp/sys/class/power_supply/tablet/status"
for tone in day night; do
  QT_QPA_PLATFORM=offscreen QT_QUICK_BACKEND=software python -B main.py \
    --config config/shell.example.json --screen apps --tone "$tone" \
    --fake-root "$tmp" --screenshot "$tmp/status-$tone.png"
done
printf '%s\n' "$tmp"
```
Розмір PNG 1536×2048; смуга верхні 60 px. Знімки не комітити. CLI offline використовує системні синтетичні файли, не живий BlueZ/NM; детальні BT/частота перевіряються в test_status_qml через live. Для приймання потрібен реальний знімок смуги з підключеними пристроями і фактичними даними.

## 8. Перевірка на планшеті та відкат (лише план)
Після окремого дозволу зберегти фактичну версію shell/ і status.json, провести незалежний огляд та повний тестовий прогін. Розгорнути лише shell/. Перевірити обидві теми, усі перемикачі, 0/1/5/6/10/11/16 і mute, заряджання та низьку батарею без штучного розряджання, BT on/off/відсутність, 1/2/3 пристрої з/без Battery1, SSID 2,4/5/обидва, зміни точки та сон. Home↔apps, settings, built-in, shade, зовнішнє вікно кнопкою й жестом; швидке повторення і пара home_arrived/workspace. Зняти відео/виміряти пропущені кадри та CPU/PSS, перевірити tray layer-shell, теми і читабельність 100 під час заряджання. Відкат — повернути попередній прийнятий shell/ (не дані користувача), штатний перезапуск за дозволом. Не змінюємо system/, статус JSON, CI, пакети, пристрої чи налаштування мережі.

## Джерела, 09.12.2026
- https://bluez.readthedocs.io/en/latest/device-api/ — Device1, Connected, Adapter, Icon/Class/Appearance.
- https://bluez.readthedocs.io/en/latest/battery-api/ — Battery1.Percentage.
- https://www.bluetooth.com/wp-content/uploads/Files/Specification/HTML/Assigned_Numbers/out/en/index-en.html — Appearance 0x0941–0x0944, 0x0841–0x0845, HID і Class of Device.
- https://networkmanager.dev/docs/api/latest/gdbus-org.freedesktop.NetworkManager.AccessPoint.html — Frequency, Ssid, LastSeen.
- https://github.com/NetworkManager/NetworkManager/blob/main/introspection/org.freedesktop.NetworkManager.Device.Wireless.xml — ActiveAccessPoint, GetAllAccessPoints.
- SKLO Pad OS 3085cba: StatusBar, Battery, Theme, SvgArt, desktop_runtime, dbus_adapter, main, Main, Surface, WindowObserver, наявні тести.
