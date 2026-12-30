<!-- SPDX-License-Identifier: CC-BY-SA-4.0 -->
# Знімок пам'яті після падіння sway

29.12.2026 о 16:43 sway 1.10.1 упав (segfault у даних libwayland-server), причини з журналу не видно. Рішення Андрія: зберігати знімок, лише для sway, лише на планшеті, не більше двох останніх.

- Пакет `systemd-coredump`; його правило ядра замінює `/etc/sysctl.d/50-coredump.conf`.
- `/usr/local/sbin/sklo-coredump` пропускає тільки процес `sway`, після запису нового лишає два найновіші знімки (не записався — старі не чіпає). Інші програми відкидає.
- Знімки — `/var/lib/systemd/coredump/core.sway.*`, старші за 2 тижні прибирає systemd-tmpfiles. У знімку можуть бути зображення екрана й буфер обміну: з планшета не виносити без згоди Андрія.
- Перегляд: `sudo coredumpctl list`, `sudo coredumpctl info sway`.
- Відкат: прибрати три файли, `sudo apt purge systemd-coredump`, перезапуск (або записати `core` у `/proc/sys/kernel/core_pattern`).
