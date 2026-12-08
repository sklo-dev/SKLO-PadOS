// SPDX-License-Identifier: GPL-2.0-or-later
import QtQuick

Item {
    id: page
    objectName: "youtubeProgram"
    required property var theme
    required property string typeface
    required property var controller
    signal keyboardRequested()
    signal keyboardHideRequested()
    property bool confirmDisconnect: false
    property bool showPrivacy: false
    function back() {
        if (confirmDisconnect) { confirmDisconnect = false; return true }
        if (showPrivacy) { showPrivacy = false; return true }
        return controller ? controller.back() : false
    }
    readonly property bool connected: !!controller && controller.account.length > 0
    readonly property bool busy: !!controller && controller.busy
    // Attribution is separate from the independent app's title. No bundled brand art.
    Image {
        id: brand
        x: 0; y: 0; width: 130; height: 38
        source: page.controller ? page.controller.brand : ""
        sourceSize: Qt.size(260, 76); fillMode: Image.PreserveAspectFit
        asynchronous: false; cache: false
    }
    SettingText {
        x: 144; y: 0; width: 576; height: 42
        theme: page.theme; typeface: page.typeface; role: "muted"
        text: page.connected ? "Канал: " + page.controller.account : "SKLO · Незалежний клієнт YouTube"
        elide: Text.ElideRight; wrapMode: Text.NoWrap
    }
    Loader {
        id: body
        y: 52; width: parent.width; height: parent.height - 156
        active: !!page.controller
        sourceComponent: page.showPrivacy || !page.connected ? setup : browse
    }
    Component {
        id: setup
        Flickable {
            id: scroll
            objectName: "youtubeSetup"
            clip: true; contentWidth: width; contentHeight: setupColumn.height + 16
            boundsBehavior: Flickable.StopAtBounds
            Column {
                id: setupColumn
                width: scroll.width; spacing: 8
                SettingText {
                    width: parent.width; height: 62
                    theme: page.theme; typeface: page.typeface; metric: theme.typeScale.title2
                    text: page.connected ? "Приватність і дозволи" : "Підключити обліковий запис"
                }
                SettingText {
                    width: parent.width; height: implicitHeight + 8
                    theme: page.theme; typeface: page.typeface
                    text: "SKLO використовує YouTube Data API лише для читання вашого каналу, підписок, плейлистів та пошуку. Дозвіл Google зберігається у KeePassXC (Secret Service). Дані списків — лише в пам’яті до закриття. Мініатюри надходять від YouTube; перегляд відкриває штатний сайт із його рекламою, cookies та обліковим записом. SKLO не збирає паролі Google, не завантажує відео і не передає дані іншим сервісам. Використовуючи клієнт, ви погоджуєтеся з умовами YouTube. Видалення локальних даних не видаляє відео чи плейлисти на YouTube. Питання — власнику проєкту SKLO."
                    wrapMode: Text.WordWrap
                }
                Row {
                    spacing: 8
                    SettingButton { width: 232; height: 48; theme: page.theme; typeface: page.typeface; label: "Умови YouTube"; onClicked: page.controller.link("terms") }
                    SettingButton { width: 232; height: 48; theme: page.theme; typeface: page.typeface; label: "Приватність Google"; onClicked: page.controller.link("privacy") }
                    SettingButton { width: 232; height: 48; theme: page.theme; typeface: page.typeface; label: "Дозволи Google"; onClicked: page.controller.link("permissions") }
                }
                SettingText {
                    visible: !page.connected; width: parent.width; height: visible ? implicitHeight + 8 : 0
                    theme: page.theme; typeface: page.typeface; metric: theme.typeScale.callout
                    text: "1. Створіть власний проєкт Google Cloud; увімкніть YouTube Data API v3.\n2. Google Auth Platform → Audience: Personal (один власник), або External → In production. У Testing дозвіл спливає через 7 днів.\n3. Clients → Create client → Desktop app. Область youtube.readonly.\n4. У KeePassXC увімкніть Secret Service й розблокуйте базу в цьому сеансі. Додайте офіційний локальний логотип за README.\n5. Погодьтеся нижче, введіть Client ID і Client secret, потім увійдіть у Google в браузері."
                }
                Row {
                    visible: !page.connected; height: visible ? 48 : 0; spacing: 8
                    SettingButton { width: 232; height: 48; theme: page.theme; typeface: page.typeface; label: "Google Cloud"; onClicked: page.controller.link("cloud") }
                    SettingButton { width: 232; height: 48; theme: page.theme; typeface: page.typeface; label: "Режим Personal"; onClicked: page.controller.link("personal") }
                    SettingButton { width: 232; height: 48; theme: page.theme; typeface: page.typeface; label: "Оформлення"; onClicked: page.controller.link("brand") }
                }
                SettingButton {
                    objectName: "youtubeConsent"; width: parent.width; height: visible ? 52 : 0
                    visible: !page.connected && (!page.controller.accepted || !page.controller.checked)
                    theme: page.theme; typeface: page.typeface; filled: true; enabled: !page.busy
                    label: page.controller.accepted ? "Повторити перевірку сховища" : "Погоджуюсь з умовами та приватністю"
                    onClicked: { page.keyboardHideRequested(); page.controller.acceptPrivacy() }
                }
                Loader {
                    width: parent.width; height: active ? 186 : 0
                    active: !page.connected && page.controller.accepted && page.controller.checked
                    sourceComponent: Column {
                        spacing: 8
                        Rectangle {
                            width: parent.width; height: 54; radius: 12
                            color: page.theme.colorFor("card"); border.color: page.theme.colorFor("line")
                            TextInput {
                                id: clientId; objectName: "youtubeClientId"
                                anchors.fill: parent; anchors.margins: 12
                                clip: true; color: page.theme.colorFor("primary"); font.family: page.typeface; font.pixelSize: 17
                                maximumLength: 256; activeFocusOnTab: false; selectByMouse: true
                                inputMethodHints: Qt.ImhNoPredictiveText | Qt.ImhNoAutoUppercase | Qt.ImhSensitiveData
                                SettingText { anchors.fill: parent; theme: page.theme; typeface: page.typeface; role: "muted"; text: "Client ID"; visible: !clientId.text && !clientId.activeFocus }
                                TapHandler { onTapped: { clientId.forceActiveFocus(); page.keyboardRequested() } }
                            }
                        }
                        Rectangle {
                            width: parent.width; height: 54; radius: 12
                            color: page.theme.colorFor("card"); border.color: page.theme.colorFor("line")
                            TextInput {
                                id: secret; objectName: "youtubeClientSecret"
                                anchors.fill: parent; anchors.margins: 12
                                clip: true; color: page.theme.colorFor("primary"); font.family: page.typeface; font.pixelSize: 17
                                maximumLength: 256; activeFocusOnTab: false; echoMode: TextInput.Password
                                inputMethodHints: Qt.ImhHiddenText | Qt.ImhSensitiveData | Qt.ImhNoPredictiveText | Qt.ImhNoAutoUppercase
                                SettingText { anchors.fill: parent; theme: page.theme; typeface: page.typeface; role: "muted"; text: "Client secret"; visible: !secret.text && !secret.activeFocus }
                                TapHandler { onTapped: { secret.forceActiveFocus(); page.keyboardRequested() } }
                            }
                        }
                        SettingButton {
                            width: parent.width; height: 54; theme: page.theme; typeface: page.typeface
                            label: "Увійти через Google"; filled: true
                            enabled: !page.busy && clientId.text.length > 0 && secret.text.length > 0
                            onClicked: {
                                page.keyboardHideRequested()
                                page.controller.connectAccount(clientId.text, secret.text)
                                secret.clear(); clientId.clear()
                            }
                        }
                    }
                }
                SettingButton {
                    width: parent.width; height: 52; theme: page.theme; typeface: page.typeface
                    label: "Відключити та видалити локальні дані"; role: "criticalFill"; enabled: !page.busy
                    onClicked: page.confirmDisconnect = true
                }
            }
        }
    }
    Component {
        id: browse
        Item {
            id: listing
            objectName: "youtubeBrowse"
            Row {
                id: tabs; spacing: 6
                Repeater {
                    model: [{kind:"subscriptions", title:"Підписки"}, {kind:"playlists", title:"Мої плейлисти"}, {kind:"search", title:"Пошук"}]
                    delegate: SettingButton {
                        required property var modelData
                        width: 236; height: 52; theme: page.theme; typeface: page.typeface
                        label: modelData.title; filled: page.controller.kind === modelData.kind
                        enabled: !page.busy
                        onClicked: { page.keyboardHideRequested(); page.controller.tab(modelData.kind, "") }
                    }
                }
            }
            Item {
                id: controls; y: 60; width: parent.width; height: 54
                Rectangle {
                    width: parent.width - 132; height: 50; radius: 12
                    color: page.theme.colorFor("card"); border.color: page.theme.colorFor("line")
                    visible: page.controller.kind === "search"
                    TextInput {
                        id: query; objectName: "youtubeSearch"
                        anchors.fill: parent; anchors.margins: 12; clip: true
                        color: page.theme.colorFor("primary"); font.family: page.typeface; font.pixelSize: 17
                        maximumLength: 200; activeFocusOnTab: false; selectByMouse: true
                        SettingText { anchors.fill: parent; theme: page.theme; typeface: page.typeface; role: "muted"; text: "Знайти відео"; visible: !query.text && !query.activeFocus }
                        TapHandler { onTapped: { query.forceActiveFocus(); page.keyboardRequested() } }
                        onAccepted: { if (!page.busy) { page.keyboardHideRequested(); page.controller.tab("search", text) } }
                    }
                }
                SettingButton {
                    x: parent.width-120; width: 120; height: 50; theme: page.theme; typeface: page.typeface
                    label: "Шукати"; filled: true; visible: page.controller.kind === "search"
                    enabled: !page.busy && query.text.trim().length > 0
                    onClicked: { page.keyboardHideRequested(); page.controller.tab("search", query.text) }
                }
                SettingButton {
                    width: 236; height: 50; theme: page.theme; typeface: page.typeface
                    label: "Нові відео"; filled: true; visible: page.controller.kind === "subscriptions"
                    enabled: !page.busy && page.controller.rows.length > 0
                    onClicked: page.controller.recent()
                }
                SettingText {
                    anchors.fill: parent; theme: page.theme; typeface: page.typeface; metric: theme.typeScale.title2
                    text: page.controller.heading; elide: Text.ElideRight; wrapMode: Text.NoWrap
                    visible: !["subscriptions", "search"].includes(page.controller.kind)
                }
            }
            ListView {
                id: list; objectName: "youtubeRows"; y: 122; width: parent.width; height: parent.height-y-60
                model: page.controller.rows; clip: true; spacing: 8; cacheBuffer: 0; reuseItems: true
                boundsBehavior: Flickable.StopAtBounds
                enabled: !page.busy
                delegate: Rectangle {
                    id: card; required property var modelData
                    width: list.width; height: 106; radius: 12; color: page.theme.colorFor("card")
                    Rectangle { x: 10; y: 8; width: 152; height: 90; radius: 8; color: page.theme.colorFor("line") }
                    Image {
                        x: 10; y: 8; width: 152; height: 90
                        source: card.modelData.thumbnail; sourceSize: Qt.size(304,180)
                        fillMode: Image.PreserveAspectFit; asynchronous: true; cache: false
                    }
                    SettingText {
                        x: 176; y: 8; width: parent.width-x-12; height: 54
                        theme: page.theme; typeface: page.typeface; metric: theme.typeScale.headline
                        text: card.modelData.title; maximumLineCount: 2; elide: Text.ElideRight
                    }
                    SettingText {
                        x: 176; y: 64; width: parent.width-x-12; height: 34
                        theme: page.theme; typeface: page.typeface; role: "muted"; metric: theme.typeScale.callout
                        text: [card.modelData.channel, card.modelData.duration].filter(s => !!s).join(" · ")
                        elide: Text.ElideRight; wrapMode: Text.NoWrap
                    }
                    TapHandler { onTapped: { page.keyboardHideRequested(); page.controller.select(card.modelData.kind, card.modelData.id) } }
                    Accessible.role: Accessible.Button; Accessible.name: card.modelData.title
                }
                SettingText {
                    anchors.centerIn: parent; width: parent.width-20
                    theme: page.theme; typeface: page.typeface; role: "muted"; horizontalAlignment: Text.AlignHCenter
                    visible: list.count === 0
                    text: page.busy ? "Завантажую…" : "Немає результатів. Виберіть вкладку або виконайте пошук."
                }
            }
            SettingButton {
                x: 0; y: parent.height-52; width: 320; height: 48
                theme: page.theme; typeface: page.typeface; label: "Наступна сторінка"; enabled: page.controller.more && !page.busy
                onClicked: page.controller.nextPage()
            }
            SettingText {
                x: 334; y: parent.height-52; width: parent.width-x; height: 48
                theme: page.theme; typeface: page.typeface; role: "muted"; metric: theme.typeScale.footnote
                text: "Відео відкривається у штатному плеєрі YouTube."
            }
        }
    }
    Row {
        y: parent.height-98; spacing: 8
        SettingButton {
            width: 230; height: 44; theme: page.theme; typeface: page.typeface
            label: page.showPrivacy ? "До списків" : "Приватність"; visible: page.connected
            onClicked: { page.keyboardHideRequested(); page.showPrivacy = !page.showPrivacy }
        }
        SettingButton {
            width: 230; height: 44; theme: page.theme; typeface: page.typeface
            label: "Скасувати запит"; visible: page.busy; onClicked: page.controller.cancel()
        }
    }
    SettingText {
        y: parent.height-52; width: parent.width; height: 48; theme: page.theme; typeface: page.typeface
        metric: theme.typeScale.footnote; role: page.controller && page.controller.error ? "criticalFill" : "muted"
        text: !page.controller ? "" : page.controller.error || page.controller.quotaLabel
        maximumLineCount: 2; elide: Text.ElideRight
    }
    Rectangle {
        anchors.fill: parent; z: 10; color: page.theme.colorFor("overlay"); visible: page.confirmDisconnect
        MouseArea { anchors.fill: parent }
        Rectangle {
            anchors.centerIn: parent; width: 540; height: 240; radius: 16; color: page.theme.colorFor("card")
            SettingText {
                x: 20; y: 20; width: 500; height: 100; theme: page.theme; typeface: page.typeface
                text: "Відкликати дозвіл Google і видалити локальні дані? Ваші відео, підписки та плейлисти на YouTube залишаться."
            }
            SettingButton { x: 20; y: 146; width: 240; height: 56; theme: page.theme; typeface: page.typeface; label: "Скасувати"; onClicked: page.confirmDisconnect = false }
            SettingButton {
                x: 280; y: 146; width: 240; height: 56; theme: page.theme; typeface: page.typeface
                label: "Відключити"; role: "criticalFill"; onClicked: { page.confirmDisconnect = false; page.showPrivacy = false; page.controller.disconnectAccount() }
            }
        }
    }
}
