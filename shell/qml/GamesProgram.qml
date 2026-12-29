// SPDX-License-Identifier: GPL-2.0-or-later
import QtQuick

// Одна сторінка для чотирьох програм: Злиття й Змійка — «консоль»
// (поле згори, хрестовина знизу), Сапер і Пасьянс — поле на весь екран.
FocusScope {
    id: page
    objectName: "gamesProgram"
    required property var theme
    required property string typeface
    required property var controller
    property bool presented: visible && enabled
    property bool initialized: false
    property bool zoom: false
    property bool flagMode: false
    property bool confirming: false
    property bool discardPrompt: false
    property bool touched: false
    property bool goalSeen: false
    property bool bannerClosed: false
    signal closeRequested()
    property int confirmOption: 0
    readonly property bool gameVisible: presented && visible && !confirming
    readonly property string kind: controller ? controller.kind : ""
    readonly property var gameState: controller ? controller.board : ({})
    readonly property var records: controller ? controller.scores : ({})
    readonly property bool console_: kind === "merge" || kind === "snake"
    readonly property bool resumed: !!controller && controller.resumed === true && !touched
    readonly property var titles: ({merge: "Злиття", mines: "Сапер", cards: "Пасьянс", snake: "Змійка"})
    readonly property var speeds: ["Повільна", "Звичайна", "Швидка"]
    readonly property var levels: ["8×8", "12×12", "12×20"]
    readonly property real deckHeight: console_ ? Math.max(204, Math.round(height * .34)) : 0
    readonly property bool finished: {
        const d = gameState
        return kind === "mines" ? d.status === "won" || d.status === "lost"
            : kind === "cards" ? d.won === true : d.ended === true
    }
    focus: true

    function back() {
        if (confirming) { confirming = false; discardPrompt = false; return true }
        return false
    }
    // Завершену партію нема чого втрачати: нова починається без запитання.
    function requestNew(option) {
        discardPrompt = false; confirmOption = option
        if (finished) restart()
        else confirming = true
    }
    function requestDiscard() { discardPrompt = true; confirming = true }
    function restart() {
        if (discardPrompt) {
            controller.discardUnsaved()
            discardPrompt = false
            confirming = false
            closeRequested()
            return
        }
        confirming = false
        touched = true
        controller.restart(confirmOption)
        page.forceActiveFocus()
    }
    function act(action) {
        const d = gameState
        touched = true
        if (action.op === "new") requestNew(action.option)
        else if (action.op === "again") {
            controller.restart(d.speed); controller.pauseSnake()
        } else if (action.op === "undo") controller.undo()
        else if (action.op === "zoom") { zoom = !zoom; boardScroll.contentX = 0; boardScroll.contentY = 0 }
        else if (action.op === "pause") controller.pauseSnake()
        else if (action.op === "speed") controller.setSnakeSpeed((d.speed + 1) % 3)
        else if (action.op === "finish") controller.finishCards()
        page.forceActiveFocus()
    }
    function syncPresented() {
        if (initialized && controller) controller.setPresented(gameVisible)
    }
    onGameVisibleChanged: syncPresented()
    onControllerChanged: syncPresented()
    Component.onCompleted: {
        goalSeen = gameState.goal === true
        initialized = true; syncPresented()
    }
    onKindChanged: field.reset()
    onGameStateChanged: {
        if (kind === "merge" && !gameState.goal) goalSeen = false
        if (!finished) bannerClosed = false
    }
    Keys.onPressed: function(ev) {
        if (!gameVisible || !console_) return
        const directions = ({[Qt.Key_Left]: "left", [Qt.Key_Right]: "right", [Qt.Key_Up]: "up", [Qt.Key_Down]: "down"})
        if (directions[ev.key]) {
            touched = true
            if (!ev.isAutoRepeat || kind === "merge") field.sendDirection(directions[ev.key])
            ev.accepted = true
        }
    }

    Rectangle { anchors.fill: parent; color: page.theme.canvas }

    Item {
        anchors.fill: parent
        enabled: page.gameVisible

        // Рядок рахунку «консольних» ігор.
        Item {
            visible: page.console_
            x: page.theme.spaceXxl; width: page.width - 2 * x; height: 56
            TnText {
                id: title
                height: parent.height; theme: page.theme; size: 26; weight: Font.Bold
                text: page.titles[page.kind] || ""
            }
            TnText {
                objectName: "gamesStatus"
                anchors.left: title.right; anchors.leftMargin: page.theme.spaceMd
                anchors.right: scoreRow.left; anchors.rightMargin: page.theme.spaceMd
                height: parent.height; theme: page.theme; size: 14; weight: Font.DemiBold
                color: page.gameState.ended ? page.theme.danger : page.theme.inkMuted
                text: {
                    const d = page.gameState
                    if (page.kind === "snake")
                        return d.ended ? "Зіткнення" : !d.paused ? "У грі" : page.resumed ? "Пауза · збережена партія" : "Пауза"
                    return d.ended ? "Ходів немає" : page.resumed ? "Збережена партія" : ""
                }
            }
            Row {
                id: scoreRow
                anchors.right: parent.right; height: parent.height; spacing: page.theme.spaceSm
                TnText { height: parent.height; theme: page.theme; size: 16; color: page.theme.inkMuted; text: "Рахунок" }
                TnText {
                    height: parent.height; theme: page.theme; size: 20; weight: Font.Bold; mono: true
                    color: page.theme.accent; text: String(page.gameState.score || 0)
                }
                Item { width: page.theme.spaceSm; height: 1 }
                TnText { height: parent.height; theme: page.theme; size: 16; color: page.theme.inkMuted; text: "Рекорд" }
                TnText {
                    objectName: "gamesRecord"
                    height: parent.height; theme: page.theme; size: 20; weight: Font.Bold; mono: true
                    text: String(page.records[page.kind] || 0)
                }
            }
        }

        // Єдиний компактний рядок Сапера.
        Rectangle {
            visible: page.kind === "mines"
            width: parent.width; height: 60; color: page.theme.surface
            Row {
                anchors.centerIn: parent; spacing: 6
                Row {
                    height: 48; spacing: 4; width: 68
                    TnIcon { anchors.verticalCenter: parent.verticalCenter; width: 16; name: "flag"; ink: page.theme.danger }
                    TnText {
                        objectName: "gamesFlags"
                        height: parent.height; theme: page.theme; size: 14; weight: Font.Bold; mono: true
                        text: (page.gameState.flags || 0) + "/" + (page.gameState.count || 0)
                    }
                }
                Column {
                    width: 84; anchors.verticalCenter: parent.verticalCenter
                    TnText {
                        objectName: "gamesTime"
                        width: parent.width; theme: page.theme; size: 16; weight: Font.Bold; mono: true
                        text: (page.gameState.elapsed || 0) + " с"
                    }
                    TnText {
                        objectName: "gamesRecord"
                        width: parent.width; theme: page.theme; size: 11; color: page.theme.inkMuted
                        readonly property var best: (page.records.mines || [])[page.gameState.level]
                        text: page.resumed ? "Продовжено" : "Рекорд: " + (best === null || best === undefined ? "—" : best + " с")
                    }
                }
                Repeater {
                    model: [{label: "Відкрити", flag: false, w: 74}, {label: "Прапорець", flag: true, w: 84}]
                    TnButton {
                        required property var modelData
                        objectName: "gamesAction"
                        theme: page.theme; width: modelData.w; height: 48; size: 13
                        label: modelData.label
                        kind: page.flagMode !== modelData.flag ? "alt" : modelData.flag ? "danger" : "primary"
                        onClicked: { page.flagMode = modelData.flag; page.forceActiveFocus() }
                    }
                }
                TnButton {
                    objectName: "gamesAction"
                    theme: page.theme; width: 84; height: 48; size: 13
                    label: page.zoom ? "До поля" : "Збільшити"
                    kind: page.zoom ? "soft" : "surface"
                    onClicked: page.act({op: "zoom"})
                }
                Row {
                    spacing: 2
                    Repeater {
                        model: page.levels
                        TnButton {
                            required property int index
                            required property string modelData
                            objectName: "gamesAction"
                            theme: page.theme; width: 52; height: 48; size: 13
                            label: modelData
                            kind: page.gameState.level === index ? "primary" : "alt"
                            onClicked: if (page.gameState.level !== index) page.act({op: "new", option: index})
                        }
                    }
                }
                TnButton {
                    objectName: "gamesAction"
                    theme: page.theme; width: 78; height: 48; size: 13
                    label: "Нова гра"
                    onClicked: page.act({op: "new", option: page.gameState.level})
                }
            }
        }

        // Єдиний компактний рядок Пасьянсу.
        Rectangle {
            visible: page.kind === "cards"
            width: parent.width; height: 60; color: page.theme.surface
            Column {
                x: page.theme.spaceMd; anchors.verticalCenter: parent.verticalCenter
                width: parent.width - cardActions.width - 3 * x
                TnText { width: parent.width; theme: page.theme; size: 17; weight: Font.Bold; text: "Пасьянс" }
                TnText {
                    objectName: "gamesRecord"
                    width: parent.width; theme: page.theme; size: 12; color: page.theme.inkMuted
                    text: "Перемог: " + (page.records.cards || 0) + " · Колода: " + (page.gameState.stock || 0)
                          + (page.resumed ? " · збережено" : "")
                }
            }
            Row {
                id: cardActions
                anchors.right: parent.right; anchors.rightMargin: page.theme.spaceMd
                anchors.verticalCenter: parent.verticalCenter; spacing: 6
                TnButton {
                    objectName: "gamesAction"
                    theme: page.theme; width: 86; height: 48; size: 13; label: "Нова гра"
                    onClicked: page.act({op: "new", option: page.gameState.draw})
                }
                TnButton {
                    objectName: "gamesAction"
                    theme: page.theme; width: 92; height: 48; size: 13; label: "Скасувати"
                    enabled: page.gameState.undo === true
                    onClicked: page.act({op: "undo"})
                }
                TnText { height: 48; theme: page.theme; size: 12; color: page.theme.inkMuted; text: "Здача:" }
                Row {
                    spacing: 2
                    Repeater {
                        model: [1, 3]
                        TnButton {
                            required property int modelData
                            objectName: "gamesAction"
                            theme: page.theme; width: 48; height: 48; size: 14
                            label: String(modelData)
                            kind: page.gameState.draw === modelData ? "primary" : "alt"
                            onClicked: if (page.gameState.draw !== modelData) page.act({op: "new", option: modelData})
                        }
                    }
                }
                TnButton {
                    objectName: "gamesAction"
                    theme: page.theme; width: 100; height: 48; size: 13; label: "Завершити"
                    kind: enabled ? "primary" : "alt"
                    enabled: page.gameState.allOpen === true && !page.gameState.won
                    onClicked: page.act({op: "finish"})
                }
            }
        }

        Rectangle {
            id: arena
            objectName: "gamesArena"
            visible: page.console_
            x: page.theme.spaceLg; y: 56
            width: page.width - 2 * x
            height: Math.max(100, page.height - page.deckHeight - y - page.theme.spaceSm)
            radius: page.theme.radiusLarge
            color: page.theme.surface
            border.width: 1; border.color: page.theme.borderStrong
        }
        Flickable {
            id: boardScroll
            objectName: "gamesBoardScroll"
            x: page.console_ ? arena.x + 6 : page.theme.spaceSm
            y: page.console_ ? arena.y + 6 : 68
            width: page.width - 2 * x
            height: page.console_ ? arena.height - 12 : Math.max(100, page.height - y - page.theme.spaceSm)
            clip: true
            interactive: page.kind === "mines" && page.zoom
            boundsBehavior: Flickable.StopAtBounds
            contentWidth: field.width; contentHeight: field.height
            GameBoard { id: field; game: page; viewport: boardScroll }
        }

        GameDeck {
            visible: page.console_
            theme: page.theme
            y: page.height - height; width: page.width; height: page.deckHeight
            hint: page.kind === "snake" ? "Хрестовина або змах по полю · початок і пауза кнопкою"
                                        : "Хрестовина або змах по полю · рівні плитки об'єднуються"
            actions: {
                const d = page.gameState
                if (page.kind === "merge") return [
                    {label: "Скасувати", icon: "reset", op: "undo", active: d.undo === true},
                    {label: "Нова гра", icon: "plus", op: "new", option: 0, primary: true}]
                if (page.kind === "snake") return [
                    {label: d.ended ? "Грати знову" : !d.paused ? "Пауза" : d.score > 0 ? "Продовжити" : "Почати",
                     icon: d.paused ? "play" : "pause", op: d.ended ? "again" : "pause", primary: true},
                    {label: page.speeds[d.speed] || "", op: "speed", active: !d.ended},
                    {label: "Нова гра", op: "new", option: d.speed}]
                return []
            }
            onDirection: function(value) {
                page.touched = true
                field.sendDirection(value)
                page.forceActiveFocus()
            }
            onAction: function(item) { page.act(item) }
        }

        // Підсумок партії.
        Item {
            id: result
            objectName: "gamesResult"
            readonly property var d: page.gameState
            readonly property bool goal: page.kind === "merge" && d.goal === true && !page.goalSeen
            visible: !!page.controller && (goal || (page.finished && !page.bannerClosed))
            // Сапер лишає поле видимим: лише смуга знизу.
            x: boardScroll.x; width: boardScroll.width
            y: page.kind === "mines" ? page.height - height - page.theme.spaceXxl : boardScroll.y
            height: page.kind === "mines" ? card.height : boardScroll.height
            Rectangle {
                visible: page.kind !== "mines"
                anchors.fill: parent; color: page.theme.scrim; radius: page.theme.radiusPanel
            }
            MouseArea { visible: page.kind !== "mines"; anchors.fill: parent }
            Rectangle {
                id: card
                anchors.centerIn: parent
                width: Math.min(420, parent.width - 24); height: column.height + 40
                radius: page.theme.radiusDialog
                color: page.theme.surface
                border.width: 1; border.color: page.theme.borderStrong
                MouseArea { anchors.fill: parent }
                Column {
                    id: column
                    x: 20; y: 20; width: parent.width - 40; spacing: page.theme.spaceMd
                    TnText {
                        objectName: "gamesResultTitle"
                        width: parent.width; horizontalAlignment: Text.AlignHCenter
                        theme: page.theme; size: 22; weight: Font.Bold
                        text: page.kind === "mines" ? (result.d.status === "won" ? "Поле розміновано!" : "Натрапили на міну")
                            : page.kind === "cards" ? "Пасьянс складено!"
                            : page.kind === "snake" ? "Гру завершено"
                            : result.goal ? "Плитка 2048 зібрана!" : "Ходів більше немає"
                    }
                    TnText {
                        width: parent.width; horizontalAlignment: Text.AlignHCenter
                        theme: page.theme; color: page.theme.inkMuted
                        text: page.kind === "mines" ? "Час: " + (result.d.elapsed || 0) + " с"
                            : page.kind === "cards" ? "Усього перемог: " + (page.records.cards || 0)
                            : "Рахунок: " + (result.d.score || 0) + " · Рекорд: " + (page.records[page.kind] || 0)
                    }
                    Row {
                        width: parent.width; spacing: page.theme.spaceMd
                        TnButton {
                            objectName: "gamesResultSecond"
                            visible: page.kind === "mines" || (page.kind === "merge" && (result.goal || result.d.undo === true))
                            theme: page.theme; kind: "alt"; height: 52
                            width: (column.width - page.theme.spaceMd) / 2
                            label: page.kind === "mines" ? "Поле" : result.goal ? "Грати далі" : "Скасувати"
                            onClicked: {
                                if (page.kind === "mines") page.bannerClosed = true
                                else if (result.goal) page.goalSeen = true
                                else page.act({op: "undo"})
                                page.forceActiveFocus()
                            }
                        }
                        TnButton {
                            objectName: "gamesResultNew"
                            theme: page.theme; kind: "primary"; height: 52
                            width: page.kind === "mines" || (page.kind === "merge" && (result.goal || result.d.undo === true))
                                   ? (column.width - page.theme.spaceMd) / 2 : column.width
                            label: page.kind === "snake" ? "Грати знову" : "Нова гра"
                            onClicked: page.act({op: page.kind === "snake" ? "again" : "new",
                                                 option: page.kind === "mines" ? result.d.level
                                                       : page.kind === "cards" ? result.d.draw : 0})
                        }
                    }
                }
            }
        }

        Rectangle {
            visible: !!page.controller && page.controller.warning !== ""
            x: page.theme.spaceSm; width: page.width - 2 * x
            y: page.height - height - page.theme.spaceXs; height: 56
            radius: page.theme.radiusControl
            color: page.theme.surfaceRaised
            border.width: 1; border.color: page.theme.danger
            TnText {
                objectName: "gamesWarning"
                x: page.theme.spaceMd; height: parent.height
                width: parent.width - 2 * x - (discard.visible ? discard.width : 0)
                theme: page.theme; size: 14; color: page.theme.danger
                wrapMode: Text.Wrap; maximumLineCount: 2
                text: page.controller ? page.controller.warning : ""
            }
            TnButton {
                id: discard
                objectName: "gamesDiscard"
                anchors.right: parent.right; anchors.rightMargin: 4
                anchors.verticalCenter: parent.verticalCenter
                theme: page.theme; kind: "danger"; width: 190; height: 48; label: "Вийти без запису"
                visible: !!page.controller && page.controller.saveFailed
                onClicked: page.requestDiscard()
            }
        }
    }

    TnConfirm {
        anchors.fill: parent; z: 20
        visible: page.confirming
        theme: page.theme
        destructive: page.discardPrompt
        message: page.discardPrompt ? "Вийти без збереження змін? Попередній файл не буде змінено."
                                    : "Почати нову партію? Поточну буде втрачено."
        acceptText: page.discardPrompt ? "Вийти" : "Почати"
        onAccepted: page.restart()
        onRejected: { page.confirming = false; page.discardPrompt = false }
    }
}
