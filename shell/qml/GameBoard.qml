// SPDX-License-Identifier: GPL-2.0-or-later
import QtQuick

// Одне полотно й одна область дотику на все поле будь-якої з чотирьох ігор.
Canvas {
    id: field
    objectName: "gamesBoard"
    required property var game
    required property Item viewport
    readonly property var theme: game.theme
    readonly property string kind: game.kind
    readonly property var state_: game.gameState
    readonly property bool day: theme.blend >= .5
    readonly property bool zoomed: kind === "mines" && game.zoom
    // Змійка (поле 16×20) у ширшій за висоту рамці лягає боком і заповнює її.
    readonly property bool transposed: kind === "snake" ? viewport.width > viewport.height
        : kind === "mines" && viewport.width > viewport.height * 1.2
    readonly property int cols: kind === "merge" ? 4 : (state_.cols || 1)
    readonly property int rows: kind === "merge" ? 4 : (state_.rows || 1)
    readonly property int visualCols: transposed ? rows : cols
    readonly property int visualRows: transposed ? cols : rows
    readonly property real fitCell: Math.max(1, Math.floor(Math.min((viewport.width - 4) / visualCols, (viewport.height - 4) / visualRows)))
    readonly property real zoomCell: Math.max(60, Math.round(fitCell * 1.25))
    width: zoomed ? Math.max(viewport.width, visualCols * zoomCell + 4) : viewport.width
    height: zoomed ? Math.max(viewport.height, visualRows * zoomCell + 4) : viewport.height
    readonly property real cell: Math.max(1, Math.floor(Math.min((width - 4) / visualCols, (height - 4) / visualRows)))
    readonly property real gridLeft: Math.floor((width - cell * visualCols) / 2)
    readonly property real gridTop: Math.floor((height - cell * visualRows) / 2)
    readonly property int logicalCells: kind === "cards" ? 52 : cols * rows

    readonly property real cardGap: 8
    readonly property real cardW: Math.floor(Math.min((width - 4 - 6 * cardGap) / 7, Math.max(48, height * .2)))
    readonly property real cardH: Math.round(cardW * 1.38)
    readonly property real cardLeft: (width - 7 * cardW - 6 * cardGap) / 2
    readonly property real tableauY: cardH + 16
    readonly property real wasteFan: Math.min(32, cardW * .32)

    property var dragSource: null
    property var selection: null
    readonly property bool hasSelection: !!selection
    property real pressX: 0
    property real pressY: 0
    property real dragX: 0
    property real dragY: 0
    property bool moved: false
    property bool held: false

    function clearDrag() { dragSource = null; moved = false; held = false; requestPaint() }
    function reset() { selection = null; clearDrag() }
    onSelectionChanged: requestPaint()
    // Вибір скидається лише зміною самих карт, а не будь-яким сигналом моделі.
    property string layout_: ""
    onState_Changed: {
        const d = state_
        const next = kind === "cards" ? JSON.stringify([d.tableau, d.hidden, d.waste, d.homes, d.stock]) : ""
        if (next !== layout_) { layout_ = next; selection = null }
        requestPaint()
    }
    onWidthChanged: requestPaint()
    onHeightChanged: requestPaint()
    onTransposedChanged: requestPaint()
    onDayChanged: requestPaint()
    Connections {
        target: field.theme
        function onBlendChanged() { field.requestPaint() }
    }

    function box(ctx, x, y, w, h, fill, stroke, r, line) {
        const radius = Math.max(0, Math.min(r, w / 2, h / 2))
        ctx.beginPath(); ctx.moveTo(x + radius, y); ctx.lineTo(x + w - radius, y)
        ctx.quadraticCurveTo(x + w, y, x + w, y + radius); ctx.lineTo(x + w, y + h - radius)
        ctx.quadraticCurveTo(x + w, y + h, x + w - radius, y + h); ctx.lineTo(x + radius, y + h)
        ctx.quadraticCurveTo(x, y + h, x, y + h - radius); ctx.lineTo(x, y + radius)
        ctx.quadraticCurveTo(x, y, x + radius, y); ctx.closePath()
        if (fill) { ctx.fillStyle = fill; ctx.fill() }
        if (stroke) { ctx.strokeStyle = stroke; ctx.lineWidth = line || 1; ctx.stroke() }
    }
    function label(ctx, t, x, y, size, color, limit, mono) {
        ctx.font = "bold " + Math.floor(size) + 'px "' + (mono ? theme.monoFamily : theme.fontFamily) + '"'
        ctx.textAlign = "center"; ctx.textBaseline = "middle"; ctx.fillStyle = color
        ctx.fillText(String(t), x, y, limit)
    }
    function disk(ctx, x, y, r, color) {
        ctx.beginPath(); ctx.arc(x, y, r, 0, Math.PI * 2); ctx.fillStyle = color; ctx.fill()
    }
    function cellPoint(index) {
        const x = index % cols, y = Math.floor(index / cols)
        return {x: gridLeft + (transposed ? y : x) * cell, y: gridTop + (transposed ? x : y) * cell}
    }
    function cellAt(x, y) {
        const c = Math.floor((x - gridLeft) / cell), r = Math.floor((y - gridTop) / cell)
        if (c < 0 || r < 0 || c >= visualCols || r >= visualRows) return -1
        return transposed ? c * cols + r : r * cols + c
    }
    function sendDirection(dir) {
        if (transposed && kind === "snake")
            dir = ({left: "up", right: "down", up: "left", down: "right"})[dir]
        game.controller.direction(dir)
    }

    // Плитки 2…2048 помітні й різні; порожні клітинки тихі в обох темах.
    readonly property var nightTiles: [["#2a434e","#ecf6f5"], ["#3b6472","#f3faf9"], ["#2a6d67","#f4fffd"],
        ["#22877c","#ffffff"], ["#3ea394","#09201e"], ["#7fe2cc","#08201d"], ["#d4a548","#141b22"],
        ["#e39a42","#141b22"], ["#dc7b3e","#ffffff"], ["#d45e52","#ffffff"], ["#f2c94c","#141b22"]]
    readonly property var dayTiles: [["#c6dbe4","#14213a"], ["#aedbd2","#14213a"], ["#83cec0","#0e2422"],
        ["#52b9a9","#09201d"], ["#289889","#ffffff"], ["#0f766e","#ffffff"], ["#e8b84b","#14213a"],
        ["#e09638","#14213a"], ["#d47335","#ffffff"], ["#c84e4e","#ffffff"], ["#d9a026","#14213a"]]
    function tileColors(value) {
        const table = day ? dayTiles : nightTiles
        return table[Math.min(table.length, Math.round(Math.log2(value))) - 1]
    }
    readonly property color emptyTile: day ? "#e9f1f0" : "#16262f"
    readonly property var numberInks: day
        ? ["#1b5fbf","#17763c","#c22f2c","#6b3fb5","#8a5200","#0f766e","#14213a","#4a6270"]
        : ["#7fb8f5","#7fe2a0","#f28482","#c3a2f5","#f2c166","#5fd7d7","#eaf4f2","#8da7ae"]

    function merge(ctx) {
        const d = state_, pad = Math.max(3, cell * .035)
        for (let i = 0; i < 16; i++) {
            const p = cellPoint(i), v = d.cells[i], colors = v ? tileColors(v) : null
            box(ctx, p.x + pad, p.y + pad, cell - 2 * pad, cell - 2 * pad, v ? colors[0] : emptyTile, null, 18)
            if (v)
                label(ctx, v, p.x + cell / 2, p.y + cell / 2, Math.min(48, cell * .34, cell * 1.4 / String(v).length),
                      colors[1], cell - 12, true)
        }
    }
    function snake(ctx) {
        const d = state_, w = visualCols * cell, h = visualRows * cell
        box(ctx, gridLeft, gridTop, w, h, theme.canvasDeep, null, theme.radiusSmall)
        ctx.beginPath()
        for (let c = 1; c < visualCols; c++) { ctx.moveTo(gridLeft + c * cell, gridTop); ctx.lineTo(gridLeft + c * cell, gridTop + h) }
        for (let r = 1; r < visualRows; r++) { ctx.moveTo(gridLeft, gridTop + r * cell); ctx.lineTo(gridLeft + w, gridTop + r * cell) }
        ctx.strokeStyle = theme.border; ctx.lineWidth = 1; ctx.stroke()
        box(ctx, gridLeft, gridTop, w, h, null, theme.borderStrong, theme.radiusSmall)
        if (d.food >= 0) { const p = cellPoint(d.food); disk(ctx, p.x + cell / 2, p.y + cell / 2, cell * .32, theme.warning) }
        for (let i = d.body.length - 1; i >= 0; i--) {
            const p = cellPoint(d.body[i])
            ctx.globalAlpha = i ? .7 : 1
            box(ctx, p.x + 2, p.y + 2, cell - 4, cell - 4, theme.accent, null, cell * .24)
            ctx.globalAlpha = 1
        }
    }
    function mineShape(ctx, x, y, r, color) {
        ctx.beginPath()
        for (let i = 0; i < 4; i++) {
            const a = i * Math.PI / 4
            ctx.moveTo(x - Math.cos(a) * r, y - Math.sin(a) * r); ctx.lineTo(x + Math.cos(a) * r, y + Math.sin(a) * r)
        }
        ctx.strokeStyle = color; ctx.lineWidth = Math.max(1.5, r * .18); ctx.stroke()
        disk(ctx, x, y, r * .62, color)
    }
    function mines(ctx) {
        const d = state_, pad = Math.max(1, Math.min(3, cell * .035)), round = Math.min(10, cell * .14)
        const closed = day ? theme.surfaceAlt : theme.surfaceRaised
        const open = day ? theme.surfaceRaised : theme.canvasDeep
        for (let i = 0; i < cols * rows; i++) {
            const p = cellPoint(i), x = p.x, y = p.y, v = d.cells[i]
            const shown = v >= 0
            box(ctx, x + pad, y + pad, cell - 2 * pad, cell - 2 * pad,
                v === -3 ? theme.danger : shown ? open : closed,
                v === -3 ? null : shown ? theme.border : theme.borderStrong, round)
            if (v > 0) label(ctx, v, x + cell / 2, y + cell / 2, Math.max(11, cell * .5), numberInks[v - 1], cell - 4, true)
            if (v === -3) mineShape(ctx, x + cell / 2, y + cell / 2, cell * .3, theme.dangerInk)
            if (v === -2) {
                ctx.fillStyle = theme.ink; ctx.fillRect(x + cell * .32, y + cell * .24, Math.max(2, cell * .07), cell * .54)
                ctx.beginPath(); ctx.moveTo(x + cell * .38, y + cell * .24); ctx.lineTo(x + cell * .76, y + cell * .39)
                ctx.lineTo(x + cell * .38, y + cell * .54); ctx.closePath(); ctx.fillStyle = theme.danger; ctx.fill()
            }
        }
    }

    function columnX(i) { return cardLeft + i * (cardW + cardGap) }
    // Висоти карт стовпця: стискаються, щоб довгий стос завжди вміщався.
    function offsets(count, hidden) {
        const open = Math.max(0, count - hidden - 1)
        const room = height - tableauY - cardH - 4
        let down = 16, up = Math.min(36, cardH * .27)
        if (hidden * down + open * up > room) {
            down = 10
            if (open) up = Math.max(5, Math.min(up, (room - hidden * down) / open))
        }
        const result = []
        for (let j = 0, y = 0; j < count; j++) { result.push(y); y += j < hidden ? down : up }
        return result
    }
    function suitShape(ctx, s, x, y, r, color) {
        ctx.fillStyle = color
        if (s === 1) {
            ctx.beginPath(); ctx.moveTo(x, y - r); ctx.lineTo(x + r * .75, y); ctx.lineTo(x, y + r); ctx.lineTo(x - r * .75, y); ctx.closePath(); ctx.fill()
        } else if (s === 2 || s === 3) {
            ctx.save(); ctx.translate(x, y); if (s === 3) ctx.rotate(Math.PI)
            ctx.beginPath(); ctx.moveTo(0, r); ctx.bezierCurveTo(-r * .25, r * .65, -r * 1.15, 0, -r * .92, -r * .5)
            ctx.bezierCurveTo(-r * .76, -r * 1.02, -r * .23, -r * .99, 0, -r * .49)
            ctx.bezierCurveTo(r * .23, -r * .99, r * .76, -r * 1.02, r * .92, -r * .5)
            ctx.bezierCurveTo(r * 1.15, 0, r * .25, r * .65, 0, r); ctx.closePath(); ctx.fill(); ctx.restore()
            if (s === 3) { ctx.fillStyle = color; ctx.fillRect(x - r * .16, y + r * .25, r * .32, r * .72) }
        } else {
            disk(ctx, x, y - r * .44, r * .50, color); disk(ctx, x - r * .45, y + r * .12, r * .50, color); disk(ctx, x + r * .45, y + r * .12, r * .50, color)
            ctx.fillStyle = color; ctx.fillRect(x - r * .14, y + r * .16, r * .28, r * .76)
        }
    }
    // Обличчя карти світле в обох темах, щоб масті читались однаково.
    function card(ctx, c, x, y, hidden) {
        if (hidden) {
            box(ctx, x, y, cardW, cardH, day ? "#1b5e63" : "#13303d", day ? "#ffffff" : "#4e8f86", 10)
            box(ctx, x + 6, y + 6, cardW - 12, cardH - 12, null, "#4e8f86", 7)
            box(ctx, x + cardW * .35, y + cardH * .39, cardW * .3, cardW * .3, null, "#7fe2cc", 5, 2)
            return
        }
        box(ctx, x, y, cardW, cardH, day ? "#ffffff" : "#eef4f2", day ? "#8aa0a8" : "#0a1920", 10)
        const s = Math.floor(c / 13), r = c % 13 + 1, color = s === 1 || s === 2 ? "#c92a35" : "#132038"
        const text = ({1: "A", 11: "J", 12: "Q", 13: "K"})[r] || String(r)
        label(ctx, text, x + cardW * .2, y + 16, Math.min(22, cardW * .27), color, cardW * .42, true)
        suitShape(ctx, s, x + cardW * .76, y + 16, Math.min(11, cardW * .13), color)
        suitShape(ctx, s, x + cardW * .5, y + cardH * .62, Math.min(24, cardW * .25), color)
    }
    function slot(ctx, x, y, text) {
        box(ctx, x, y, cardW, cardH, theme.surfaceAlt, theme.borderStrong, 10)
        if (text) label(ctx, text, x + cardW / 2, y + cardH / 2, Math.min(16, cardW * .2), theme.inkMuted, cardW - 4)
    }
    function mark(ctx, x, y, h) { box(ctx, x - 1, y - 1, cardW + 2, h + 2, null, theme.accent, 11, 4) }
    function cards(ctx) {
        const d = state_
        const stockX = columnX(0), wasteX = columnX(1)
        if (d.stock) {
            card(ctx, 0, stockX, 2, true)
            label(ctx, d.stock, stockX + cardW / 2, 2 + cardH / 2, Math.min(18, cardW * .24), "#eaf4f2", cardW - 8, true)
        } else slot(ctx, stockX, 2, "Знову")
        slot(ctx, wasteX, 2, "Скид")
        // Ходить лише верхня карта; інші дві — віяло.
        for (let i = 0; i < d.waste.length; i++) card(ctx, d.waste[i], wasteX + i * wasteFan, 2, false)
        if (selection && selection.source === 8 && d.waste.length)
            mark(ctx, wasteX + (d.waste.length - 1) * wasteFan, 2, cardH)
        for (let s = 0; s < 4; s++) {
            const x = columnX(s + 3), p = d.homes[s]
            if (p.length) card(ctx, p[p.length - 1], x, 2, false)
            else { slot(ctx, x, 2, ""); suitShape(ctx, s, x + cardW / 2, 2 + cardH / 2, Math.min(20, cardW * .22), theme.inkSubtle) }
            if (selection && selection.source === s + 9) mark(ctx, x, 2, cardH)
        }
        for (let i = 0; i < 7; i++) {
            const p = d.tableau[i], x = columnX(i), ys = offsets(p.length, d.hidden[i])
            if (!p.length) slot(ctx, x, tableauY, "K")
            for (let j = 0; j < p.length; j++) {
                if (moved && dragSource && dragSource.source === i && j >= dragSource.start) ctx.globalAlpha = .35
                card(ctx, p[j], x, tableauY + ys[j], j < d.hidden[i])
                ctx.globalAlpha = 1
            }
            if (selection && selection.source === i && selection.start < p.length)
                mark(ctx, x, tableauY + ys[selection.start], ys[p.length - 1] - ys[selection.start] + cardH)
        }
        if (moved && dragSource && dragSource.source !== 7) {
            const src = dragSource.source
            const stack = src < 7 ? d.tableau[src].slice(dragSource.start) : src === 8 ? d.waste.slice(-1) : d.homes[src - 9].slice(-1)
            ctx.globalAlpha = .9
            for (let j = 0; j < stack.length; j++)
                card(ctx, stack[j], dragX - dragSource.offsetX, dragY - dragSource.offsetY + j * 30, false)
            ctx.globalAlpha = 1
        }
    }
    function hitCard(x, y) {
        const d = state_
        if (y >= 2 && y <= 2 + cardH) {
            if (x >= columnX(0) && x <= columnX(0) + cardW) return {source: 7, start: 0, offsetX: 0, offsetY: 0}
            const wx = columnX(1) + Math.max(0, d.waste.length - 1) * wasteFan
            if (d.wasteCount && x >= wx && x <= wx + cardW) return {source: 8, start: d.wasteCount - 1, offsetX: x - wx, offsetY: y - 2}
            for (let i = 0; i < 4; i++) {
                const cx = columnX(i + 3), p = d.homes[i]
                if (p.length && x >= cx && x <= cx + cardW) return {source: i + 9, start: p.length - 1, offsetX: x - cx, offsetY: y - 2}
            }
        } else if (y >= tableauY) {
            for (let i = 0; i < 7; i++) {
                const cx = columnX(i), p = d.tableau[i]
                if (x < cx || x > cx + cardW || !p.length) continue
                const ys = offsets(p.length, d.hidden[i])
                if (y > tableauY + ys[p.length - 1] + cardH) continue
                let start = p.length - 1
                while (start > 0 && y < tableauY + ys[start]) start--
                if (start >= d.hidden[i]) return {source: i, start: start, offsetX: x - cx, offsetY: y - tableauY - ys[start]}
            }
        }
        return null
    }
    function destCard(x, y) {
        if (y >= 2 && y <= 2 + cardH) {
            for (let i = 0; i < 4; i++) if (x >= columnX(i + 3) && x <= columnX(i + 3) + cardW) return i + 9
        } else if (y >= tableauY && y <= height) {
            for (let i = 0; i < 7; i++) if (x >= columnX(i) && x <= columnX(i) + cardW) return i
        }
        return -1
    }
    // Дотик: хід вибраного на це місце, інакше на дім, інакше вибір карти чи стосу.
    function tapCard(source, x, y) {
        const chosen = selection, target = destCard(x, y)
        if (source && source.source === 7) { selection = null; game.controller.deal(); return }
        if (chosen && target >= 0 && target !== chosen.source
                && game.controller.cardMove(chosen.source, chosen.start, target)) return
        if (!source || (chosen && chosen.source === source.source && chosen.start === source.start)) {
            selection = null
        } else if (!game.controller.cardHome(source.source, source.start)) {
            selection = {source: source.source, start: source.start}
        }
    }

    onPaint: {
        const ctx = getContext("2d")
        ctx.clearRect(0, 0, width, height)
        if (!kind || !game.controller) return
        if (kind === "cards") cards(ctx)
        else if (kind === "merge") merge(ctx)
        else if (kind === "mines") mines(ctx)
        else snake(ctx)
    }
    MouseArea {
        anchors.fill: parent
        enabled: field.game.gameVisible && !!field.kind
        pressAndHoldInterval: 500
        preventStealing: !field.zoomed
        onPressed: function(mouse) {
            field.game.touched = true
            field.pressX = mouse.x; field.pressY = mouse.y
            field.dragX = mouse.x; field.dragY = mouse.y
            field.moved = false; field.held = false
            field.dragSource = field.kind === "cards" ? field.hitCard(mouse.x, mouse.y) : null
        }
        onPositionChanged: function(mouse) {
            if (!pressed) return
            field.dragX = mouse.x; field.dragY = mouse.y
            if (Math.hypot(mouse.x - field.pressX, mouse.y - field.pressY) > 12) field.moved = true
            if (field.kind === "cards" && field.moved && field.dragSource) field.requestPaint()
        }
        onPressAndHold: function(mouse) {
            if (field.kind === "mines" && !field.moved) {
                field.held = true
                const i = field.cellAt(mouse.x, mouse.y)
                if (i >= 0) field.game.controller.mine(i, true)
            }
        }
        onReleased: function(mouse) {
            const dx = mouse.x - field.pressX, dy = mouse.y - field.pressY
            const moved = field.moved || Math.hypot(dx, dy) > 12
            if (field.kind === "merge" || field.kind === "snake") {
                if (moved) field.sendDirection(Math.abs(dx) > Math.abs(dy) ? (dx > 0 ? "right" : "left") : (dy > 0 ? "down" : "up"))
            } else if (field.kind === "mines" && !field.held && !moved) {
                const i = field.cellAt(mouse.x, mouse.y)
                if (i >= 0) {
                    const v = field.state_.cells[i]
                    field.game.controller.mine(i, field.game.flagMode && (v === -1 || v === -2))
                }
            } else if (field.kind === "cards") {
                const s = field.dragSource
                if (!moved) field.tapCard(s, mouse.x, mouse.y)
                else if (s && s.source !== 7) {
                    const target = field.destCard(mouse.x, mouse.y)
                    if (target >= 0) field.game.controller.cardMove(s.source, s.start, target)
                }
            }
            field.clearDrag(); field.game.forceActiveFocus()
        }
        onCanceled: field.clearDrag()
    }
}
