# Зависання перезапуску й вимкнення після s2idle на Xiaomi Mi Pad 2

Дослідження виконано 8 грудня 2026 року. У цьому сеансі окремий GitHub-конектор до `sklo-dev/SKLO-PadOS` недоступний, а публічний веб-пошук не дав доступу до приватних гілок чи `kp/sklo-mipad2-kernel.patch`, тому точний код SKLO-PadOS, `system/sleep-xhci` і `system/sleep-wifi-cycle` незалежно не прочитано. Станом на дату дослідження kernel.org показує Linux 7.3.8 як актуальний stable, 7.4-rc6 як mainline pre-release та 6.12.121 як актуальний longterm у гілці 6.12.

## Висновок

Найсильніший висновок із наданих проб та upstream-коду такий: **поки немає доказу, що зависає саме фінальний ACPI/EFI reset або S5; значно правдоподібнішим є зависання всередині спільної для reboot і poweroff фази `device_shutdown()` або безпосередньо після неї, спричинене некоректним станом пристрою/шини після platform/noirq частини suspend-resume**. І `kernel_restart()`, і `kernel_power_off()` проходять через зупинку пристроїв; `device_shutdown()` обходить пристрої у зворотному порядку та викликає їхні `shutdown`-обробники, а з `initcall_debug` перед кожним таким викликом друкує назву пристрою. Лише після цієї фази reboot переходить до `syscore_shutdown()` і `machine_restart()`, а poweroff — до `syscore_shutdown()` і `machine_power_off()`.

Тому напис `Journal stopped` не локалізує проблему: це лише означає, що systemd уже далеко зайшов у користувацькій фазі вимкнення. Він не показує, чи ядро застрягло у `device_shutdown()`, `syscore_shutdown()`, x86 reset, Atom PMC S5, чи деінде після переходу з userspace до ядра. Сам upstream прямо рекомендує для shutdown-hang зберігати пізні повідомлення ядра через UART або, коли UART немає, через pstore.

Наданий факт, що `pm_test=devices` проблему не відтворює, а `pm_test=platform` відтворює, є особливо важливим. Документація ядра визначає `devices` як тест із заморожуванням процесів і suspend пристроїв, а `platform` — як глибший тест із проходженням додаткової платформної частини. Отже, це звужує пошук до того, що додається після device-level suspend, але **не доводить входження у реальний S0I3 і не доводить, що причина саме в PMC або ACPI**.

Моя практична рекомендація: **не переносити жоден “схожий” патч із нових ядер навмання. Спочатку одним коротким контрольованим тестом отримати останній `device_shutdown()` breadcrumb після s2idle для reboot і poweroff окремо.** Якщо доступний уже зібраний `CONFIG_PSTORE_CONSOLE`/EFI pstore, перша проба має бути `initcall_debug` + збереження kernel log у pstore; якщо pstore не підтриманий, друга за якістю альтернатива — netconsole, але його треба вважати активним втручанням, бо за наданими даними сам факт підключення netconsole вже змінював результат. Upstream прямо описує pstore як спосіб зберегти shutdown logs після апаратного reset, а `device_shutdown()` із `initcall_debug` друкує `shutdown` безпосередньо перед кожним драйверним callback.

## Вхідні факти та що вони насправді доводять

Нижче — **факти, надані керівником розробки, а не незалежно відтворені мною**: без попереднього сну reboot/poweroff штатні 19/19; після реального s2idle — 0/6; `pm_test=platform` відтворює, `devices` — ні; на `platform` unbind будь-якого з i915/xHCI/brcmfmac прибирає зависання; на реальному сні найстабільніший обхід — unbind xHCI до сну, але він одночасно залишає xHCI у D0 і знищує досягнення S0I3; `ip link down/up` після resume має лише 3/4; netconsole після resume — 3/3; після resume інколи є i915 atomic/page-flip помилки.

Ця сукупність **не узгоджується з простою моделлю “один драйвер завжди зависає у своєму `.shutdown()`”**. Якщо на `pm_test=platform` відв’язування будь-якого з трьох дуже різних пристроїв усуває симптом, це більше схоже на спільний стан платформи — PCI/ACPI power-resource, interrupt/DMA, PUNIT/PMC, ordering/timing або shared dependency — ніж на єдину незалежну помилку трьох драйверів. Це висновок за поведінкою, не доведений root cause.

При цьому xHCI залишається найсильнішим окремим кандидатом. У сучасному upstream `xhci-pci` уже містить спеціальні обхідні механізми для платформ, де D3cold під час s2idle зламаний, і перед suspend може заборонити D3cold для пристроїв із відповідним quirk; код окремо містить Intel-specific PM workarounds, SSIC handling та власний shutdown, який викликає `xhci_shutdown()` і чистить MSI-X. Це доводить, що клас “xHCI + s2idle + платформний power state” є реальним і відомим ядру, але **не доводить**, що конкретний Cherry Trail xHCI Mi Pad 2 потребує саме існуючого `XHCI_BROKEN_D3COLD_S2I`.

Cherry Trail має ще одну відому історичну особливість: upstream у 2020 році виправляв ACPI s2idle wake handling саме на Bay Trail/Cherry Trail, де периферія — “typically the XHCI controller” — могла подавати wake через окремий механізм. Це важливий доказ того, що xHCI на цій платформі тісно пов’язаний із платформною частиною s2idle, але цей старий fix стосувався wakeup, а не зависання наступного shutdown, тому переносити його як пояснення поточного дефекту не можна.

S0I3 із `pmc_atom` також не можна ототожнювати з самим `s2idle`: документація ядра визначає s2idle як загальний software suspend, а `pmc_atom` окремо спостерігає/перевіряє Atom power-islands і навіть повідомляє про PMC clocks, які можуть перешкоджати S0i3. Отже, факт “S0I3 = 0 після xHCI-unbind workaround” означає, що обхід змінив глибину SoC idle, але сам по собі не встановлює причинний зв’язок між S0I3 і наступним shutdown-hang.

## Шляхи reboot, poweroff і найбільш імовірні місця зависання

Для **reboot** шлях у поточному upstream виглядає концептуально так: reboot notifier → `device_shutdown()` → restart-prepare handlers → migrate to reboot CPU → `syscore_shutdown()` → `machine_restart()`. `reboot=` змінює саме x86-механізм фінального reset: `acpi`, `efi`, `kbd`, `triple`, `pci`, а також warm/cold/force варіанти. Тому тест `reboot=efi` проти `reboot=acpi` має діагностичну цінність **лише якщо доведено, що система доходить до `machine_restart()`**; якщо вона зависає в xHCI/i915/PCI shutdown до цього, жоден `reboot=` root cause не виправить.

Для **poweroff** шлях відрізняється після спільної device-shutdown фази. На Atom upstream `pmc_atom` для Bay Trail/Cherry Trail реєструє legacy `pm_power_off = pmc_power_off`, а сам `pmc_power_off()` програмує PM1 control на S5 і `SLEEP_ENABLE`. Отже, якщо reboot і poweroff однаково зависають **до** рядків `Restarting system`/`Power down`, підозра на сам S5/PMC стає слабшою; якщо reboot дістанеться до `Restarting system`, але poweroff зупиниться після `Power down`, тоді Atom PMC/S5 буде окремим сильним кандидатом.

`device_shutdown()` обходить глобальний список пристроїв **назад** і спочатку блокує новий runtime suspend через `pm_runtime_get_noresume()`/`pm_runtime_barrier()`. Це робить сценарій “після resume якийсь пристрій/parent bridge залишився у неконсистентному runtime-PM або power-resource стані, а shutdown тепер чекає чи торкається його в іншому порядку” цілком технічно можливим.

i915 має власний PCI `.shutdown`, а сучасний код дисплейної частини спеціально блокує користувацький HW access під час unload/suspend/shutdown. Надані `Atomic commit failed: Device or resource busy` і `Page-flip failed` після resume тому є релевантним симптомом порушеного display state, але не доказом, що саме i915 висить під час shutdown.

`brcmfmac` PCIe у сучасному upstream має suspend/resume через `brcmf_pcie_pm_enter_D3()` / `brcmf_pcie_pm_leave_D3()` і при невдалому “hot resume” може повністю видалити та заново probe пристрій. BCM4356 прямо є в таблиці PCIe пристроїв драйвера. Це узгоджується з наданим спостереженням про повторне завантаження firmware після D3cold, але в upstream `pci_driver` brcmfmac немає окремого `.shutdown` callback; отже, якщо `initcall_debug` покаже зависання саме на Wi‑Fi function, треба дивитися також PCI core/parent bridge shutdown, а не шукати неіснуючу `brcmfmac .shutdown`.

## Топ гіпотез

**Найімовірніша — спільний platform/PCI/ACPI power-state дефект після platform/noirq resume.** За неї говорять надані результати `devices` проти `platform`, ефект від unbind трьох різних пристроїв, нестабільний ефект Wi‑Fi cycling та факт, що `device_shutdown()` знову синхронізує runtime PM і проходить PCI/device callbacks у певному порядку. Проти неї — поки немає жодного stack trace, останнього shutdown-device breadcrumb або точного PCI/PMC register snapshot, який показував би спільний ресурс. Дискримінуюча проба: `initcall_debug` після `pm_test=platform`, окремо reboot і poweroff, із персистентним/зовнішнім журналом; однаковий останній пристрій у кількох повторах різко звузить модель.

**Друга — xHCI 00:14.0 як головний тригер, а не обов’язково місце фінального зависання.** За неї говорить наданий результат 3/3 із pre-sleep unbind та існування в upstream спеціальних xHCI s2idle/D3cold quirks. Проти — цей workaround одночасно забороняє нормальний низькоенергетичний шлях і лишає S0I3 недосягнутим, тому він може “лікувати” проблему просто тим, що платформа вже не проходить проблемний power transition. Дискримінуюча проба має не unbind-ити xHCI, а окремо змінити **лише дозволені ядром D3cold/PM умови конкретного xHCI або його parent**, якщо точний PCI topology і sysfs це допускають; до цього будь-який quirk є передчасним. Upstream уже має модель `XHCI_BROKEN_D3COLD_S2I`, але вона призначається конкретним платформам у коді, а не є універсальною опцією для всіх Intel xHCI.

**Третя — BCM4356/root-port D3cold або його взаємодія з платформою залишає PCIe subsystem у стані, що пізніше ламає shutdown.** За неї говорять надані факти про D3cold кореневого порту, firmware reload, частковий ефект `ip link down/up`, а також сучасний upstream, де brcmfmac справді має складний D3 handshake і recovery/reprobe. Проти — pre-sleep unload brcmfmac за наданими даними не рятує, post-resume unbind навіть зависав, а існуючий 2026 upstream fix стосується іншої конкретної проблеми — відсутнього D3 ACK, головно продемонстрованого на BCM43752. Дискримінуюча проба: порівняти `initcall_debug` із Wi‑Fi у звичайному стані та з одним контрольованим state transition без зміни решти пристроїв; сам `ip link down/up` недостатній, бо він не тотожний PCI D-state transition.

i915/DSI я ставлю **четвертим**, не тому що він неважливий, а тому що надані display errors добре доводять окрему resume-проблему, але гірше пояснюють стабільний результат pre-sleep xHCI workaround. Водночас i915 не можна виключати: Cherry View має платформно-специфічну display/power логіку, і сучасний i915 явно має окремі shutdown/suspend послідовності.

## Що змінилося в новіших ядрах і що не слід переносити навмання

Є один чітко ідентифікований post-6.12 upstream-кандидат у brcmfmac: commit `6f88e6ebdc1a37eee93fcae9ae6384a03788bae4`, **`wifi: brcmfmac: Improve D3 substate entering timeout handling`**, автор Sebastian Reichel, commit 5 жовтня 2026 року. Він дозволяє продовжити suspend без D3 ACK, коли WoWL не активний, замість фатального `-EIO`. Первинна patch submission була базована на v7.3-rc1; Linux 7.3 вже вийшов 19 жовтня 2026 року, а на дату цього дослідження stable — 7.3.8.

**Цей commit не є готовим fix для Mi Pad 2.** У описі й тестуванні йдеться про firmware BCM43752/Rockchip; симптом — timeout D3_ACK, який блокує сам suspend. Наданий випадок Mi Pad 2, навпаки, успішно входить у сон і зависає на подальшому shutdown. Крім того, вже 4 листопада 2026 року з’явився follow-up patch про dead firmware після missing D3 ACK, тобто навіть цей напрям upstream ще мав наслідки після первинного fix.

У xHCI upstream існував `XHCI_BROKEN_D3COLD_S2I`, а в 2024 році AMD-specific використання цього quirk прибирали після окремого platform fix. Це важливий урок для CP1: **не копіювати сам quirk за назвою симптома, а спершу довести, що саме D3cold xHCI є необхідною умовою зависання на Mi Pad 2**.

Для i915 я **не знайшов перевіреного upstream commit у 6.13–7.3, який би прямо описував “Cherry Trail DSI: reboot/poweroff hangs after s2idle”**. Знайдені нові CherryView зміни включають, наприклад, lock-inversion fix для GGTT/VT-d у лінії 6.19, але це інша проблема і не має достатнього причинного зв’язку з даним shutdown-hang. Тому переносити такі i915 зміни без stack/breadcrumb evidence було б спекуляцією.

Для самого `pmc_atom` сучасний upstream усе ще має Cherry Trail register maps, S0i3 diagnostics та legacy Atom S5 poweroff через PM1 control; у досліджених джерелах я не знайшов конкретного post-6.12 fix, який би відповідав описаному “s2idle → наступний reboot/poweroff hang”.

Отже, **поки немає обґрунтованого “ось цей SHA треба backport-нути в CP1”**. Найближчий конкретний SHA — brcmfmac `6f88e6e…` — стосується іншого failure mode. Це важливий негативний результат дослідження, бо він не дозволяє замінити діагностику збігом ключових слів.

## Діагностика без обходу lockdown

Найцінніший інструмент тут — `initcall_debug`. Хоча назва параметра історично про initcalls, у 6.12-коді `device_shutdown()` перевіряє той самий прапорець і друкує `shutdown_pre`/`shutdown` безпосередньо перед callback конкретного пристрою. Це дає точку “куди ядро дійшло”, не потребуючи прямого запису PCI config з userspace.

Для збереження пізнього журналу найкращий не-UART варіант — pstore, **якщо ядро вже зібране з відповідним backend**. Upstream shutdown-debugging documentation прямо називає `CONFIG_PSTORE`, `CONFIG_PSTORE_CONSOLE` та backend на кшталт EFI або RAM; `printk.always_kmsg_dump=Y` змушує kernel dump ring buffer при shutdown, але якщо зависання відбувається раніше за фінальний `kmsg_dump()`, корисність залежить від console/backend behavior та фактичної конфігурації. Тому перед пробою треба лише прочитати config та наявність `/sys/fs/pstore`, а не припускати, що EFI pstore працює.

Netconsole є справжнім kernel logging channel і може передавати printk по мережі, але документація прямо попереджає, що не всі повідомлення гарантовано доходять. У цьому конкретному випадку він ще й **не є пасивним спостерігачем**, бо за наданими пробами активний netconsole 3/3 змінював результат; це може бути таймінг, мережевий traffic, інший стан brcmfmac/PCIe або interrupt activity. Тому netconsole треба використовувати як “спостереження з відомим perturbation”, а не як доказ того, що без нього поведінка та сама.

`printk.devkmsg=on` лише керує записом userspace у `/dev/kmsg`; сам по собі він не робить kernel shutdown trace детальнішим і не створює персистентного каналу. Для visibility кориснішими є `initcall_debug`, достатній console loglevel/`ignore_loglevel`, timestamps і pstore/netconsole.

`reboot=acpi`, `reboot=efi`, `reboot=pci`, `reboot=kbd`, `reboot=triple` — допустимі x86 kernel parameters. Вони не пишуть PCI config із userspace, тож lockdown не блокує сам факт використання параметра; однак `reboot=pci` змушує саме ядро використати config-space mechanism 0xcf9. Такі проби мають сенс тільки після підтвердження, що kernel дійшов до late reset path.

`pcie_aspm=off` не означає “вимкнути ASPM”: сучасна документація визначає його як “не торкатися ASPM configuration, залишити firmware state як є”. `pcie_aspm=force`, навпаки, насильно вмикає ASPM навіть там, де пристрій його не заявляє, і upstream прямо попереджає про можливі зависання; для цього дослідження `force` не рекомендований.

`pci=noacpi` вимикає використання ACPI для PCI IRQ routing/scanning і є дуже широким втручанням, здатним змінити topology/resources та побічно поламати інші пристрої; його не слід ставити серед перших проб на планшеті.

Випадкове вимкнення Secure Boot/lockdown або прямий `setpci`/`devmem` запис у PCI/PMC registers не потрібні для першої фази діагностики й не дають кращої причинної локалізації, ніж kernel-native breadcrumbs. Це також узгоджується з заданою межею проєкту: lockdown не обходити.

## Кандидати на виправлення

Найменш інвазивний кандидат — **kernel parameter**, але лише після локалізації фази. Якщо зависання відбувається вже після `Restarting system`, тоді `reboot=efi`, `reboot=acpi`, `reboot=triple`, `reboot=pci` можна порівнювати як reset paths. Якщо останній breadcrumb — конкретний PCI/device shutdown, ці параметри не є fix, бо вони виконуються пізніше.

Наступний рівень — **device-specific power quirk**, найімовірніше навколо xHCI D3cold/s2idle або PCIe root-port power resource. Це набагато кращий довгостроковий варіант, ніж shell hook із unbind: quirk може змінити саме один небезпечний transition і залишити driver lifecycle ядру. Але такий patch має бути прив’язаний до точного DMI/PCI ID Mi Pad 2 і лише після проби, яка доводить конкретну умову; інакше ризик — втратити S0I3 або wakeup, як уже видно з наданого xHCI workaround. Існуючий upstream xHCI код показує саме таку модель — quirks умовно забороняють D3cold тільки для відомих конфігурацій.

Ще вищий рівень — **порядок або семантика shutdown callback конкретного драйвера**. Якщо `initcall_debug` стабільно покаже xHCI, i915 або PCIe root port останнім пристроєм, треба вже інструментувати саме цей callback або переносити upstream fix, що змінює той самий код. `device_shutdown()` іде в reverse registration order, тому зміна порядку глобально є ризиковою; без доказу не слід переставляти driver/device shutdown як “лікування”.

Найінвазивніший кандидат — **driver patch або platform-specific quirk у CP1**. Для xHCI можливий quirk, що забороняє проблемний D3cold саме під s2idle; для PCIe root port — контроль power-resource/D3cold; для i915 — CherryView DSI resume/shutdown workaround; для brcmfmac — тільки якщо лог покаже D3/reprobe failure. Усі вони наразі гіпотези, не готові патчі. Існуючий brcmfmac commit `6f88e6e…` має використовуватися лише як reference на спосіб обробки D3 failure, а не як автоматичний backport.

## План коротких проб на планшеті

План нижче **не виконувався**. Кожна проба має змінювати одну змінну, тривати не більше приблизно п’яти хвилин, мати очевидний відкат наступним boot і вести reboot та poweroff як два окремі результати. Для кожної suspend-проби записувати: ядро, cmdline, `pm_test`, чи був реальний s2idle, S0I3 counter/state до/після, Wi‑Fi/xHCI/i915 стан, останній kernel breadcrumb і результат `reboot`/`poweroff`.

**Перша рекомендована проба:** без зміни драйверів, ASPM і D3cold увімкнути `initcall_debug` та максимальну видимість kernel messages; якщо вже доступний pstore console — використати його. Спершу один контрольний reboot без сну, потім `pm_test=platform → reboot`; аналогічно окремий poweroff. Критерій: останній повторюваний `…: shutdown` або наявність `Restarting system`/`Power down`. Якщо після кількох повторів останній device стабільний, далі працювати тільки з ним. `device_shutdown()` якраз друкує цей breadcrumb перед callback.

Друга проба — те саме після **справжнього s2idle**, але не підключати новий netconsole, якщо pstore працює: надані дані вже показують, що netconsole змінює результат. Критерій — чи той самий останній device, що й після `pm_test=platform`. Збіг різко підсилить причинну цінність `pm_test=platform`; розбіжність означатиме, що реальний low-power entry додає ще одну умову.

Третя проба, якщо breadcrumb показав xHCI або його parent: змінити **тільки один kernel-supported power-control параметр для цього пристрою**, а не unbind, і перевірити, чи збережеться S0I3 та чи зміниться shutdown. Якщо доступного безпечного per-device механізму у фактичному 6.12.118 sysfs немає — пробу пропустити, а не замінювати прямим PCI write. Upstream xHCI має окремий D3cold-s2idle quirk саме тому, що цей transition іноді platform-specific.

Четверта проба, якщо breadcrumb доходить до `Restarting system`: один boot із `reboot=efi`, контроль, потім окремий boot з іншим одним reset method — наприклад `reboot=acpi`; не змішувати з xHCI/Wi‑Fi workarounds. Якщо всі методи зависають **після** `Restarting system`, тоді вже є підстава розглядати reset/firmware path. Якщо `Restarting system` не з’являється, цю гілку дослідження закрити.

П’ята проба, якщо reboot проходить, а poweroff ні: шукати `Power down` і, якщо log дозволяє, `pmc_atom: Preparing to enter system sleep state S5`. Наявність першого без фактичного вимкнення і поява Atom PMC S5 message зроблять `pmc_atom`/S5 реальним кандидатом; до цього PMC не треба патчити.

Шоста проба — лише якщо останній пристрій brcmfmac/root port: порівняти нормальний resume з одним Wi‑Fi/PCI power transition і дивитися, чи змінюється останній shutdown breadcrumb. Не застосовувати `6f88e6e…`, доки немає в журналі саме D3_ACK failure або схожого стану; upstream patch вирішує вузький випадок missing ACK, а не довільний shutdown hang.

Сьома проба — лише якщо останній пристрій i915: повторити без паралельних xHCI/Wi‑Fi змін і зафіксувати, чи перед shutdown уже є DRM atomic/page-flip failures. Якщо shutdown-hang виникає лише в циклах, де i915 resume вже має помилки, це зробить DSI/display path сильнішим кандидатом; якщо i915 resume чистий, але shutdown висить так само, display-помилки, ймовірно, є окремим дефектом.

Мінімальна статистика для наступного рішення — не один “успіх”, а хоча б контроль + кілька повторів кожного кандидата, бо надані 1/2, 3/4 і 3/3 уже показують, що таймінг сильно впливає на результат. Це не математична гарантія; мета — не “набрати N”, а відрізнити стабільний причинний сигнал від випадкового обходу.

## Неперевірене та статус

Не перевірено точний `kernel/` дерева `sklo-dev/SKLO-PadOS`, `kp/sklo-mipad2-kernel.patch`, базовий `main`, а також вміст `system/sleep-xhci` і `system/sleep-wifi-cycle`, бо GitHub-конектор у цьому сеансі відсутній. Тому я не можу сказати, чи якийсь із наведених upstream commits уже частково є серед 80 Debian patch або власного Mi Pad 2 patch.

Не перевірено `.config` SkloCP1 для `CONFIG_PSTORE`, `CONFIG_PSTORE_CONSOLE`, EFI pstore, netconsole, `CONFIG_PM_DEBUG`, а також фактичні kernel parameters 6.12.118 Debian build. Перед будь-якою пробою їх треба **прочитати**, а не припускати.

Не знайдено upstream bug/commit, який точно збігається з повною сигнатурою **“Cherry Trail Mi Pad 2: після s2idle обидва reboot і poweroff зависають під час kernel shutdown, без сну — завжди нормальні”**. Це означає, що на сьогодні немає чесної підстави назвати конкретний готовий backport root-cause fix.

Не доведено, де саме висне ядро: `device_shutdown()`, xHCI/i915/PCI callback, `syscore_shutdown()`, `machine_restart()`, Atom PMC S5 чи firmware. Найцінніший наступний доказ — останній kernel shutdown breadcrumb.

**Топ-3 гіпотези:** shared platform/PCI/ACPI power-state defect після platform/noirq; xHCI як головний тригер цього стану; BCM4356/root-port D3cold interaction. i915/DSI залишається сильним паралельним кандидатом через resume display errors, але наразі має слабший причинний зв’язок із найстабільнішим workaround.

**Перша рекомендована проба:** `initcall_debug` + персистентний pstore, якщо він уже доступний, без unbind, без ASPM/reboot hacks; окремо `pm_test=platform → reboot` та `pm_test=platform → poweroff`, після контрольного reboot/poweroff без сну. Якщо pstore недоступний — netconsole як другий вибір, але результат маркувати як perturbative через наданий ефект 3/3.

---

Дослідження виконав ChatGPT (GPT-5.6 Sol, режим глибокого дослідження) 08.12.2026; прийняв і вніс у репозиторій Claude Code (sharedbrowser). Код репозиторію виконавцем не читався. Звірено на планшеті (08.12): CONFIG_PSTORE=y, але RAM-pstore у CP1 не зібраний, а EFI-pstore свідомо вимкнений (`/etc/modprobe.d/sklo-no-efi-pstore.conf`, стара прошивка) — тому замість pstore пропонується консоль на екрані; `initcall_debug` вмикається на льоту (`/sys/module/kernel/parameters/initcall_debug`, 0644).
