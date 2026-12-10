# 029а — власна екранна клавіатура (тільки поля оболонки)

База a19fc21, гілка feature/029a-klaviatura. Джерело архітектури: docs/029-klaviatura, docs/research/029-klaviatura.md від 08.12.2026. Лише shell/. Не встановлювати до незалежного приймання й дозволу людини.

## Взаємодія та стан

KeyboardPanel.qml — один компонент у Main.qml, створений разом із оболонкою. Показ тільки після дотику TextHold або поля Термінала; програмний focus, відкриття діалогу та повернення з overlay самі не є запитами. Main передає конкретне поле, keyboardPurpose, keyboardEnter, необов'язковий terminalTarget. Поля календарної форми також мають keyboardNext для «Далі». Стан поля не читається в Python поза безпосередньою доставкою події. Відхиляємо неактивну, недоступну, невласну, невидиму або read-only ціль; на втраті фокуса, знищенні, зміні екрана/робочого простору та oskBlocked скидаємо стан, модифікатори й повтор. «Назад» спочатку ховає клавіатуру; довге «Назад» зберігає чинну навігацію. Пасивний TapHandler у scene ховає після дотику поза полем/клавіатурою; serial не дозволяє старому дотику сховати щойно відкриту панель іншого поля. Поза полем не забираємо фокус у TextHold, щоб «Виділити все» могло лишити меню відкритим. ⌄ ховає явно. Повторний показ — лише за новим дотиком або явним «Далі» в уже відкритій клавіатурі.

keyboard_bridge.py створюється в main.py для конкретного QQuickView. Нативні QKeyEvent до сфокусованого QQuickItem обробляють курсор, виділення, maxLength, валідатор, undo, textEdited/accepted; не переприсвоюємо весь текст і не використовуємо буфер обміну для клавіш. Для Backspace — стандартна Qt-подія, перша повторна після 420 мс, подальші 98–40 мс; таймер тільки під час натискання. Термінал не використовує цей шлях для власних клавіш: KeyboardPanel → TerminalProgram.key → TerminalModel.key → чинний terminal_backend/PTY. Ctrl/Alt липкі на одну наступну клавішу, також фізичну; Esc, Tab, стрілки, | ~ / - на основній панелі. Старі terminalKeyboardBar, terminalSymbols і резерв Squeekboard у TerminalProgram вилучено.

## Розкладки

keyboard-layouts.json: version=1, languages.uk/en (по 3 рядки), layers.123/#+=, purposes (extra, enter, numeric/terminal), terminalKeys, domains. keyboard_layout.py перевіряє схему, довжини, повноту абеток, версію, дублікати JSON та верхній ліміт 32 КіБ. keys() повертає семантичні action/value/weight, не команди. Додати розкладку: змінити JSON і явно оновити дозволений набір/схему, тести та позначення мови. Невідомий purpose -> text, не додавати виконуваний JS у JSON.

- Text/multiline/search: УКР ↔ ENG одним дотиком, напис поточної мови; Shift одноразовий, другий дотик протягом 350 мс — Caps, ⇪ вимикає; 123 → #+= → АБВ; кома й крапка поруч із пробілом; ґ окремо.
- Password: повний друкований ASCII доступний на трьох сторінках; без автопідказок, навчання, журналу чи файлів історії. Око тільки показує поточне поле; скидається при закритті діалогу/клавіатури. TextHold sensitive збережено (копіювати/вирізати недоступно), фізичні Ctrl+C/X/Insert та Shift+Delete також заблоковано в секретному полі. Буфер обміну для явного вставлення користувачем залишається чинним.
- URL: / . : .ua (утримання — .ua/.de/.com/.org), Перейти; email: @ і .; search: Шукати. У базовій оболонці власних полів URL/email немає — реалізовано типи розкладок, не додано штучних полів.
- number/integer/signed/date/time/datetime/pin/passkey: цифрова панель, тільки потрібні роздільники; PIN Bluetooth може бути буквено-цифровим, тому PIN має АБВ/PIN; passkey залишається цифровим. CalculatorKeys і TimePicker вже власні великі кнопки — не замінюємо їх. Календар: назва → дата → час → тривалість → нагадування через Далі. Шлях імпорту — path, не URL.
- terminal: темний вигляд незалежно від денної теми; без autocorrect. Текстові й цифрові поля використовують токени Theme.qml.

## Геометрія та ресурси

Логічна ширина 768 pt, поля з боків по 10 pt, проміжки 5 pt, висота клавіш 52 pt. 12 однакових клавіш: (768−20−55)/12 = 57,75 pt. Усі комбінації типів, мов і сторінок перевіряються тестом мінімальної ширини 44 pt. 4–6 рядків, панель 246–360 pt. Власний viewport скорочується в Main; ProgramPanel і SettingsPanel отримують доступну висоту, Apps має прокручуваний список, Dock прихований під час вводу, діалог секрету розташовується в доступній області. Для вкладених Flickable Main підводить caret/поле до видимої області після відкриття та редагування. NotesProgram зберігає власний scroll caret. Анімація 120 мс opacity/translate, підсвітка натиснутої клавіші, без blur/shadow/вібрації. Один KeyboardPanel, Repeater міняє рядки лише при зміні типу/мови/сторінки, не створюємо нове вікно/процес на кожен показ. Немає мережевого словника/компоновщика. Реальні RSS/CPU/затримка та видимість caret на Atom не вимірювалися.

## Squeekboard та межа етапу

Власні поля більше не викликають Qt.inputMethod.show() або launcher.keyboard(True). TextHold і TerminalProgram вимикають ItemAcceptsInputMethod у позначених локальних полях через публічний QQuickItem.setFlag при створенні/фокусі. Фізична клавіатура приймає звичайні key events; системна композиція IME для цих полів навмисно відключена. Native Qt Wayland поведінку треба перевірити на Mi Pad 2. З Main прибрано підключення connect_shell_keyboard; showKeyboardRequested лишився неактивним діагностичним сигналом для регресійних тестів. Чинний зовнішній Launcher.toggle_keyboard і hideKeyboardRequested для робочих просторів/системних overlay залишено. Сторонні Chrome/qterminal, системний Squeekboard, system/, Wayland-протоколи й служби не змінено. 029б: C-помічник з input-method-v2/virtual-keyboard-v1 та layer-shell; лише після окремого дозволу і проб протоколу. Не копіювали код GPL-проєктів Squeekboard/Stevia/wvkbd.

## Wi-Fi

SettingsModel.wifiForget готує діалог з ідентифікатором наявного saved-профілю і попередженням про можливу втрату зв'язку/потребу пароля. Виконання лише після підтвердження й повторної звірки сторінки, busy і saved id. Скасування не викликає NM. Діалог пароля не автофокусує секрет, дотик відкриває власну клавіатуру; око не ховає панель і не відкриває її саме по собі. Після прийняття/скасування текст очищається, показ скидається. Не тестувати забування реальної домашньої мережі без резервного доступу.

## Тести

`cd shell && (umask 0002; QT_QPA_PLATFORM=offscreen python -B -m unittest discover -s tests)`
`cd shell && (umask 0022; QT_QPA_PLATFORM=offscreen python -B -m unittest discover -s tests)`

- test_029a_layout.py: схема, мови, усі типи/сторінки, геометрія, повний ASCII для паролів, домени, модифікатори/семантика термінала, прискорення повтору.
- test_029a_wifi_model.py: AST-витяг саме методів SettingsModel з синхронною підставною службою. Скасування, повторне підтвердження, відсутній/зниклий профіль, busy/сторінка, забути → пароль → підключення. Це не NetworkManager і не тест Qt.
- test_029a_qml.py: реальні Main/KeyboardPanel/TextHold/KeyboardBridge, програмний фокус проти touch, вставка, заміна виділення, Backspace/повтор, УКР/ENG, Shift/Caps, цифри/PIN/URL та домен, ⌄, Назад, шторка, дотик поза полем, відсутність QML warnings. URL/PIN на тестовому полі — перевірка маршрутизації, не окрема програма.
- Оновлено test_settings_qml.py: синтетичний Wi-Fi, забути/скасувати/підтвердити → повторне підключення через екранну клавіатуру, око; test_terminal_qml.py: панель 029а, Esc/Ctrl/Alt/стрілки/Enter в fake PTY; test_038a_qml.py, test_programs_qml.py, test_files_qml.py, test_022b_qml.py: нова політика/контекст клавіатури, старі меню/навігація. Не видаляємо тести інших задач.

Фактично у хмарі 10.12.2026: 12 тестів розкладок + 4 ізольованих тести Wi-Fi, 16/16 під umask 0002 (0,010 с) та 0022 (0,009 с), exit 0; повторно від непривілейованого oai (uid 1000): 16/16, 0,008 с та 0,007 с. Найменша розрахункова ширина серед усіх перевірених комбінацій — 57,75 pt. Команда `QT_QPA_PLATFORM=offscreen python -B -m unittest discover -s tests -p 'test_029a_*.py' -v` у локальній копії лише чистих Python-тестів, без QML. Точні Git blob SHA: keyboard_layout.py b826b8d40d6bb6f820e30b2e954c9b163285c819, keyboard-layouts.json 31d8106d9febf16e7891caf00fc5a9e89890a106, test_029a_layout.py 48efe90a1d265a6dc82989d887dff01ca0deede1, test_029a_wifi_model.py 875d6a855d77afb943e045a8f20fdbaf5f302853. Для settings_model.py перенесені тільки дослівні чотири методи, звірено FNV-1a двох ділянок 45090300/93f0a1e0. PySide6 6.8.2, pyte, qmllint/qmlscene відсутні в контейнері; повний набір і QML НЕ запускалися. Немає підтвердження реального Qt введення, геометрії/жестів або відсутності warnings. Потрібна незалежна перевірка перед будь-яким встановленням.

## Джерела

- docs/research/029-klaviatura.md, гілка docs/029-klaviatura (08.12.2026): локальний touch-only, семантичні клавіші, JSON, межі Wayland.
- a19fc21: Main.qml, ProgramPanel.qml, TextHold.qml, SettingsPanel.qml, TerminalProgram.qml, launcher.py, main.py, settings_model.py, ClockProgram.qml, CalculatorProgram.qml, Theme.qml.
- https://doc.qt.io/qt-6.8/qml-qtquick-textinput.html — TextInput, accepted/textEdited, валідатори, echoMode.
- https://doc.qt.io/qt-6/qquickitem.html — ItemAcceptsInputMethod і setFlag.
- https://doc.qt.io/qt-6/qkeyevent.html — QKeyEvent.
