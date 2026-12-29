// SPDX-License-Identifier: GPL-2.0-or-later
import QtQuick

Item {
    id:page
    objectName:"appsSettings"
    required property var theme
    property var manager:null
    property var iconSources:({})
    property real renderScale:1
    signal openApp(string appId)
    readonly property var current:manager?manager.selected:({})
    readonly property var confirmation:manager?manager.confirmation:({})
    readonly property bool busy:!!manager&&manager.busy
    property bool packageInfo:false
    onCurrentChanged:packageInfo=false
    function bytesText(row,key) {
        if (!row.scanned)return "Не перевірено"
        const value=row[key]
        if (value==="" || value===undefined)return "Невідомо"
        const n=Number(value)
        if(n<1024)return n+" Б"
        if(n<1048576)return (n/1024).toFixed(1)+" КіБ"
        if(n<1073741824)return (n/1048576).toFixed(1)+" МіБ"
        return (n/1073741824).toFixed(2)+" ГіБ"
    }
    function permissions(row) {
        const clock=["sklo-timer","sklo-alarm"].includes(row.app_id)
        return [
            {name:"Мережа",value:"Немає окремого контролю доступу в оболонці"},
            {name:"Камера / мікрофон",value:"Дозволи невідомі; потоки PipeWire не є дозволами"},
            {name:"Сповіщення",value:clock?"Використовує сповіщення SKLO":"Не визначено"},
            {name:"Автозапуск",value:row.app_id==="sklo-alarm"?"Планувальник працює з оболонкою":row.builtin?"Вбудовано в оболонку; відкривається за запитом":"Не визначено"}
        ]
    }
    component Note: TnText {
        width: parent ? parent.width : 0
        theme: page.theme; size: 14; color: page.theme.inkMuted; wrapMode: Text.Wrap
    }
    component Heading: TnText {
        width: parent ? parent.width : 0; height: 32
        theme: page.theme; size: 17; weight: Font.Bold
    }
    component Action: TnButton {
        width: parent ? parent.width : 0; height: 52
        theme: page.theme; kind: "surface"; size: 16; elide: Text.ElideRight
    }
    Column {
        id:header
        width:parent.width;spacing:8
        visible:!page.current.app_id
        Note {text:"Дані програм · відомі шляхи, не розмір пакета"}
        Note {visible:!!page.manager&&!!page.manager.error;text:page.manager?page.manager.error:"";color:page.theme.danger}
        Action {objectName:"appsRefresh";label:page.busy?"Перевіряємо…":"Оновити розміри";enabled:!!page.manager&&!page.busy;onClicked:page.manager.refresh(true)}
    }
    ListView {
        id:list
        objectName:"managedAppsList"
        visible:!page.current.app_id
        anchors.top:header.bottom;anchors.topMargin:12;anchors.bottom:parent.bottom;anchors.left:parent.left;anchors.right:parent.right
        clip:true;spacing:8;reuseItems:true;boundsBehavior:Flickable.StopAtBounds
        model:page.manager?page.manager.rows:[]
        delegate:Rectangle {
            required property var modelData
            width:ListView.view.width;height:76;radius:page.theme.radiusPanel
            color:hit.pressed?page.theme.accentSoft:page.theme.surface
            border.width:1;border.color:page.theme.border
            AppTile {
                x:12;y:11;tileSize:54;corner:12;tileKind:"app";tileData:modelData
                renderScale:page.renderScale;externalSource:page.iconSources["app:"+modelData.app_id]||""
                clickable:false;asyncAssets:page.theme.asyncAssets
            }
            TnText {x:80;y:10;width:parent.width-280;height:30;theme:page.theme;size:17;weight:Font.DemiBold;text:modelData.name}
            TnText {x:80;y:40;width:parent.width-280;height:26;theme:page.theme;size:14;color:page.theme.inkMuted;text:modelData.kind+(modelData.pinned?" · Dock":"")+(modelData.hidden?" · приховано":"")}
            TnText {x:parent.width-196;width:156;height:76;theme:page.theme;size:13;mono:true;color:page.theme.inkMuted;text:page.bytesText(modelData,"dataBytes");horizontalAlignment:Text.AlignRight}
            TnText {x:parent.width-30;width:20;height:76;theme:page.theme;size:20;text:"›";color:page.theme.inkSubtle}
            TapHandler { gesturePolicy: TapHandler.ReleaseWithinBounds;id:hit;enabled:!!page.manager&&!page.manager.destructiveBusy;onTapped:page.manager.select(modelData.app_id)}
            Accessible.role:Accessible.Button
            Accessible.name:modelData.name
        }
    }
    Flickable {
        id:detail
        objectName:"managedAppDetail"
        anchors.fill:parent;visible:!!page.current.app_id
        contentWidth:width;contentHeight:body.height+8;clip:true;boundsBehavior:Flickable.StopAtBounds
        onVisibleChanged:if(visible)contentY=0
        Column {
            id:body;width:parent.width;spacing:12
            Row {
                width:parent.width;spacing:18
                AppTile {
                    tileSize:82;corner:18;tileKind:"app";tileData:page.current.app_id?page.current:{app_id:"",name:"",icon:"prompt",color:"#343B45"}
                    renderScale:page.renderScale;externalSource:page.iconSources["app:"+page.current.app_id]||""
                    clickable:false;asyncAssets:page.theme.asyncAssets
                }
                Column {
                    width:parent.width-100
                    TnText {width:parent.width;height:48;theme:page.theme;size:26;weight:Font.Bold;text:page.current.name||""}
                    Note {text:page.current.kind||""}
                }
            }
            TnText {width:parent.width;height:32;theme:page.theme;size:16;mono:true;text:"Дані: "+page.bytesText(page.current,"dataBytes")+"    Кеш: "+page.bytesText(page.current,"cacheBytes")}
            Note {text:"Розмір відомих файлів, без пакетів, посилань і носіїв. Невідомо — якщо немає безпечної повної оцінки."}
            Action {objectName:"managedOpen";kind:"primary";label:"Відкрити";enabled:!page.busy&&!page.confirmation.kind;onClicked:page.openApp(page.current.app_id)}
            Action {objectName:"managedPin";label:page.current.pinned?"Прибрати з Dock":page.current.storedPin?"Прибрати з Dock (замінено вбудованою)":page.current.canPin?"Додати до Dock":"Dock заповнений";enabled:!page.busy&&!page.confirmation.kind&&!!page.current.canPin;onClicked:page.manager.togglePin()}
            Action {objectName:"managedHide";visible:!page.current.builtin;label:page.current.hidden?"Показати в меню":"Сховати з меню";enabled:!page.busy&&!page.confirmation.kind&&!!page.current.visibilityAllowed;onClicked:page.manager.toggleHidden()}
            Note {visible:!page.current.builtin;text:"Приховування не деінсталює програму, не закриває її та не прибирає з Dock."}
            Heading {text:"Дозволи (інформація)"}
            Repeater {
                model:page.permissions(page.current)
                Column {
                    required property var modelData
                    width:body.width
                    TnText {width:parent.width;height:26;theme:page.theme;text:modelData.name;weight:Font.DemiBold}
                    Note {text:modelData.value}
                }
            }
            Heading {text:"Сховище"}
            Action {objectName:"managedClearCache";kind:"dangerSoft";label:page.current.canCache?"Очистити кеш…":"Очистити кеш — недоступно";enabled:!page.busy&&!page.confirmation.kind&&!!page.current.canCache;onClicked:page.manager.prepare("cache")}
            Action {objectName:"managedDeleteData";kind:"dangerSoft";label:page.current.canData?"Видалити дані…":"Видалити дані — недоступно";enabled:!page.busy&&!page.confirmation.kind&&!!page.current.canData;onClicked:page.manager.prepare("data")}
            Note {text:page.current.canData?"Нотатки з чинного списку переміщуються в системний кошик. Власний кошик Нотаток лишається. Для звільнення місця перевірте кошик окремо.":page.current.canCache?"Видаляється тільки файл відновлюваних курсів. Курси можна отримати знову.":"Немає підтвердженого безпечного способу очищення цих даних."}
            Action {objectName:"managedPackage";kind:"dangerSoft";label:"Видалити програму…";visible:!!page.current.package;enabled:!page.busy&&!page.confirmation.kind;onClicked:page.packageInfo=!page.packageInfo}
            Note {visible:page.packageInfo;color:page.theme.ink;text:"Пакет "+(page.current.package||"")+" — системний помічник ще недоступний. Запит не відправлено. Програму не видалено."}
            Note {visible:!!page.manager&&!!page.manager.error;color:page.theme.danger;text:page.manager?page.manager.error:""}
            Action {label:"Оновити розміри";enabled:!page.busy&&!page.confirmation.kind;onClicked:page.manager.refresh(true)}
        }
    }
    // Overlay blocks every action below until explicit confirmation or cancel.
    Item {
        objectName:"managedConfirmOverlay"
        anchors.fill:parent;visible:!!page.confirmation.kind
        z:20
        Rectangle {anchors.fill:parent;color:page.theme.canvas}
        MouseArea {anchors.fill:parent;acceptedButtons:Qt.AllButtons}
        Rectangle {
            anchors.centerIn:parent;width:Math.min(parent.width-48,520);height:question.height+48
            radius:page.theme.radiusDialog;color:page.theme.surface
            border.width:1;border.color:page.theme.borderStrong
            Column {
                id:question;x:24;y:24;width:parent.width-48;spacing:16
                TnText {width:parent.width;theme:page.theme;size:20;weight:Font.Bold;wrapMode:Text.Wrap;text:page.confirmation.kind==="data"?"Перемістити нотатки в кошик?":"Безповоротно очистити кеш?"}
                Note {color:page.theme.ink;text:(page.confirmation.name||"")+" · файлів: "+(page.confirmation.count||0)+(page.confirmation.kind==="data"?". Можна відновити із системного кошика. Кошик не є резервною копією.":". Лише файл курсів, який можна завантажити знову.")}
                Action {objectName:"managedConfirm";height:56;kind:"danger";label:page.confirmation.kind==="data"?"У кошик":"Очистити кеш";enabled:!page.busy;onClicked:page.manager.confirm()}
                Action {objectName:"managedCancel";height:56;kind:"alt";label:"Скасувати";onClicked:page.manager.cancel()}
            }
        }
    }
}
