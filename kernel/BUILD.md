<!-- SPDX-License-Identifier: CC-BY-SA-4.0 -->
# Збирання SkloCP1 (Linux 6.12.118)

Кандидат інструкції, відновлений з локального env.sh, конфігурації та журналу збирання версії 6.12.118-sklocp1-3. Не перевірено повним збиранням у цьому репозиторії.

1. Візьміть чистий Debian linux-source-6.12, **6.12.118-1**. Архів linux-source-6.12.tar.xz з цього пакета має SHA-256 17cab14f737ae8cd261506833b1a88925777f59ee977e38a8c916909108ef131. Перевірте походження пакета; не використовуйте довільну новішу версію.
2. Розпакуйте в окрему робочу теку. Задайте шляхи до неї та цього репозиторію самостійно:

~~~sh
REPO=/path/to/SKLO-PadOS
SRC=/path/to/linux-source-6.12
cd "$SRC"
patch --batch --forward --fuzz=0 -p1 < "$REPO/kernel/sklo-mipad2-kernel.patch"
patch --batch --forward --fuzz=0 -p1 < "$REPO/kernel/sklo-bq25890-readback-behaviour.patch"
cp "$REPO/kernel/config-sklocp1" .config
make olddefconfig
~~~

3. Використовуйте сумісні інструменти збирання ядра. Історичне середовище містило локально розпаковані залежності; якщо повторюєте цей варіант, задайте власний корінь R. Приклад змінних з env.sh (не потрібні для штатного системного набору інструментів):

~~~sh
R=/path/to/build-dependencies
export PATH="$R/usr/bin:$PATH"
export BISON_PKGDATADIR="$R/usr/share/bison"
export M4="$R/usr/bin/m4"
export LD_LIBRARY_PATH="$R/usr/lib/x86_64-linux-gnu"
export HOSTCFLAGS="-I$R/usr/include -I$R/usr/include/x86_64-linux-gnu"
export HOSTLDFLAGS="-L$R/usr/lib/x86_64-linux-gnu -Wl,-rpath,$R/usr/lib/x86_64-linux-gnu"
export C_INCLUDE_PATH="$R/usr/include:$R/usr/include/x86_64-linux-gnu"
export LIBRARY_PATH="$R/usr/lib/x86_64-linux-gnu"
export PERL5LIB="$R/usr/share/perl5"
~~~

4. Історичний журнал показує генерацію Debian-пакетів через dpkg-buildpackage, а не підтверджує точний первинний виклик make. Типовий кандидат для перевірки в окремому середовищі: make -j1 bindeb-pkg KDEB_PKGVERSION=6.12.118-sklocp1-3. Звірте версію ядра та конфігурацію до використання. extra-modules.txt — історичний перелік додаткових модулів для формування конфігурації; готовий config-sklocp1 уже є, тому список не треба повторно застосовувати навмання.

5. Ядро й модулі для Secure Boot підписуйте власним ключем MOK. Приватний ключ не входить до джерел; не переносіть ключ із чужого пристрою. Встановлення й тест на планшеті — окремі дії після резервного копіювання.

Латки й конфігурація ядра — GPL-2.0-only; оригінальні повідомлення про авторські права та ліцензії в коді ядра зберігаються. Документація — CC-BY-SA-4.0.
