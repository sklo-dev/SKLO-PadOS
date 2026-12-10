// SPDX-License-Identifier: GPL-2.0-or-later
import QtQuick

Flickable {
    id: wizard
    objectName: "batteryCalibration"
    required property var theme
    required property string typeface
    property var controller: null
    property bool settingsBusy: false
    signal command(string action)
    readonly property var d: controller ? controller.data : ({stage:"idle",locked:false,available:false,
        error:"Майстер недоступний у цьому сеансі.",capacity:-1,health:-1,online:false,chargeBlock:"",
        mode:"",before:0,after:0,last:"",dwell:0,restWindow:0,result:"",finalObserved:false})
    readonly property string stage: d.stage
    readonly property bool inactive: ["idle","done","cancelled"].includes(stage)
    readonly property bool busy: settingsBusy || !controller || controller.busy
    readonly property bool canResume: ["starting","final_wait"].includes(stage) || (stage==="final" && !d.finalObserved)
    readonly property int step: ({idle:1,starting:2,charge:2,unplug:3,discharge:3,rest:4,
        final_wait:5,final:5,restore:6,done:6,cancelled:1})[stage] || 1
    readonly property var titles: ({
        idle:"Спершу перевіримо",starting:"Підготуймо зарядку",charge:"Зарядіть до 100 %",
        unplug:"Від’єднайте кабель",discharge:"Користуйтеся як завжди",rest:"Дайте батареї відпочити",
        final_wait:"Підключіть кабель",final:"Зарядіть одним заходом",restore:"Повертаємо налаштування",
        done:"Готово",cancelled:"Процедуру зупинено"})
    readonly property var instructions: ({
        idle:"Заряджайте на твердій поверхні при звичайній температурі. Не починайте, якщо батарея здута, пошкоджена чи сильно гріється. Це займе більше доби. Підключіть кабель.",
        starting:"Попередній режим повернуто. Підключіть кабель і знову почніть перший заряд.",
        charge:"Залиште кабель підключеним, доки датчик не покаже 100 % і Full. Потім ще дві години на зарядці. Сон і коротке дозаряджання витримку не скидають.",
        unplug:"Перший заряд завершено. Від’єднайте кабель. Не запускайте важкі задачі спеціально.",
        discharge:"Користуйтеся планшетом як завжди. Не давайте екрану згасати: автоматично змінити автосон ця версія не може. Не підключайте кабель. Страж сам безпечно вимкне планшет; не намагайтеся вичавити останній заряд.",
        rest:"Після захисного вимкнення залиште планшет вимкненим, без кабелю, не менше п’яти годин. Потім підключіть кабель і ввімкніть. Якщо ввімкнули зарано, вимкніть знову й відлічуйте нові п’ять годин без кабелю. Підтвердьте лише якщо страж вимкнув планшет і він справді відпочив, а не спав.",
        final_wait:"Підключіть кабель, якщо ще не підключили. Натисніть «Почати заряд». Не від’єднуйте до повного заряду.",
        final:"Тримайте кабель підключеним до 100 % і Full. Після перезапуску підтвердьте продовження лише якщо кабель не від’єднували. Якщо від’єднали — скасуйте.",
        restore:"Повертаємо попередній режим зарядки. Якщо помічник не відповідає, повторимо. Не починайте нову процедуру.",
        done:"Процедуру завершено. Порівняйте оцінки датчика. Батарея не стала новою. Якщо ємність не зросла, не повторюйте цикл одразу.",
        cancelled: ({
            interrupted:"Заряд або розряд було перервано. Попередній режим повернуто.",
            temperature:"Температура вийшла за межі майстра. Попередній режим повернуто.",
            voltage:"Напруга вийшла за межі майстра. Попередній режим повернуто.",
            mode:"Режим зарядки змінився під час процедури. Попередній режим повернуто.",
            error:"Під час перевірки сталася помилка. Попередній режим повернуто."
        })[d.result] || "Попередній режим зарядки повернуто."})
    contentWidth: width
    contentHeight: body.height
    clip: true
    boundsBehavior: Flickable.StopAtBounds

    Column {
        id: body
        width: wizard.width
        spacing: 16
        SettingText {
            width: parent.width; height: 32
            theme: wizard.theme; typeface: wizard.typeface; role: "muted"
            text: "Крок "+wizard.step+" із 6"
        }
        Row {
            spacing: 8
            Repeater {
                model: 6
                Rectangle {
                    required property int index
                    width: (wizard.width-40)/6; height: 10; radius: 5
                    color: wizard.theme.colorFor(index < wizard.step ? "accent" : "line")
                }
            }
        }
        SettingText {
            objectName: "calibrationStep"
            width: parent.width; height: 56; theme: wizard.theme; typeface: wizard.typeface
            metric: theme.typeScale.title1; text: wizard.titles[wizard.stage] || ""
        }
        Rectangle {
            width: parent.width; height: 180; radius: wizard.theme.cardRadius
            color: wizard.theme.colorFor("card")
            border.color: wizard.theme.colorFor("line"); border.width: 1
            // A simple original diagram, no external assets or animation.
            Rectangle {
                x: 70; y: 30; width: 118; height: 120; radius: 18
                color: "transparent"; border.color: wizard.theme.colorFor("primary"); border.width: 3
                Rectangle {
                    x: 7; width: parent.width-14; height: Math.max(0,parent.height-14)*Math.max(0,Math.min(100,wizard.d.capacity))/100
                    anchors.bottom: parent.bottom; anchors.bottomMargin: 7; radius: 10
                    color: wizard.theme.colorFor("accentSoft")
                }
                SettingText {
                    anchors.fill: parent; theme: wizard.theme; typeface: wizard.typeface; horizontalAlignment: Text.AlignHCenter
                    metric: theme.typeScale.title1; text: wizard.d.capacity >= 0 ? wizard.d.capacity+" %" : "?"
                }
            }
            Rectangle { x: 104; y: 20; width: 50; height: 10; radius: 4; color: wizard.theme.colorFor("primary") }
            SettingText {
                x: 220; y: 16; width: parent.width-240; height: 72
                theme: wizard.theme; typeface: wizard.typeface; metric: theme.typeScale.title2
                text: wizard.stage==="rest" ? "5 год вимкнено" : wizard.stage==="charge" ? "100 % + 2 год" :
                      wizard.stage==="discharge" ? "До захисного вимкнення" :
                      wizard.stage==="done" ? wizard.d.before+" → "+wizard.d.after+" мА·год" :
                      wizard.d.online ? "Кабель підключено" : "Кабель від’єднано"
            }
            SettingText {
                x: 220; y: 96; width: parent.width-240; height: 64
                theme: wizard.theme; typeface: wizard.typeface; role: "muted"
                text: wizard.stage==="charge" ? "Витримка: "+Math.floor(wizard.d.dwell/60)+" / 120 хв" :
                      wizard.stage==="rest" ? "Верхня оцінка: "+Math.floor(wizard.d.restWindow/60)+" хв; це не доказ вимкнення." :
                      wizard.d.health >= 0 ? "Оцінка ємності: "+wizard.d.health+" %" : "Немає показників датчика"
            }
        }
        SettingText {
            objectName: "calibrationInstructions"
            width: parent.width; height: implicitHeight+12; theme: wizard.theme; typeface: wizard.typeface
            text: wizard.instructions[wizard.stage] || ""
        }
        SettingText {
            objectName: "calibrationReadings"
            width: parent.width
            visible: wizard.d.available; theme: wizard.theme; typeface: wizard.typeface
            role: "muted"
            text: wizard.d.available ? "Температура батареї "+Number(wizard.d.temp).toLocaleString(Qt.locale("uk_UA"),"f",1)
                +" °C · Напруга "+Number(wizard.d.voltage).toLocaleString(Qt.locale("uk_UA"),"f",3)+" В" : ""
        }
        SettingText {
            objectName: "calibrationError"
            width: parent.width
            visible: !!wizard.d.error; theme: wizard.theme; typeface: wizard.typeface
            role: "criticalFill"; text: wizard.d.error || ""
        }
        SettingText {
            objectName: "calibrationChargeBlock"
            width: parent.width
            visible: (wizard.inactive || wizard.canResume) && !!text && text!==wizard.d.error
            theme: wizard.theme; typeface: wizard.typeface; role: "muted"
            text: wizard.d.chargeBlock
        }
        SettingButton {
            objectName: "calibrationStart"
            width: parent.width; height: 60; theme: wizard.theme; typeface: wizard.typeface
            filled: true; label: "Почати калібрування"; visible: wizard.inactive
            enabled: !wizard.busy && !wizard.d.locked && wizard.d.available && !wizard.d.chargeBlock && !!wizard.d.mode
            onClicked: wizard.command("start")
        }
        SettingButton {
            objectName: "calibrationResume"
            width: parent.width; height: 60; theme: wizard.theme; typeface: wizard.typeface
            filled: true; visible: wizard.canResume
            label: wizard.stage==="final" ? "Продовжити: кабель не від’єднувався" :
                wizard.stage==="final_wait" ? "Почати заряд" : "Увімкнути режим до 100 %"
            enabled: !wizard.busy && wizard.d.available && !wizard.d.chargeBlock && !!wizard.d.mode
            onClicked: wizard.command("resume")
        }
        SettingButton {
            objectName: "calibrationRestConfirm"
            width: parent.width; height: 60; theme: wizard.theme; typeface: wizard.typeface
            filled: true; visible: wizard.stage==="rest"
            label: "Підтверджую: вимкнення і 5 год без кабелю"
            enabled: !wizard.busy && wizard.d.available && wizard.d.restWindow>=18000
            onClicked: wizard.command("rest_confirm")
        }
        SettingButton {
            objectName: "calibrationCancel"
            width: parent.width; height: 60; theme: wizard.theme; typeface: wizard.typeface
            role: "criticalFill"; label: "Скасувати та повернути режим"
            visible: !wizard.inactive; enabled: !wizard.busy
            onClicked: wizard.command("cancel")
        }
        SettingText {
            width: parent.width; height: implicitHeight+12; theme: wizard.theme; typeface: wizard.typeface; role: "muted"
            text: "Відсоток на малюнку — показник датчика, а не шкала SKLO. Захист батареї завжди діє. Майстер не змінює автосон. Можна закрити Налаштування — стан збережеться."
        }
    }
}
