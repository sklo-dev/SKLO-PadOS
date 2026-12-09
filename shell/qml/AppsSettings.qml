// SPDX-License-Identifier: GPL-2.0-or-later
import QtQuick

Item {
    id:page
    objectName:"appsSettings"
    required property var theme
    required property string typeface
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
    Column {
        id:header
        width:parent.width;spacing:8
        visible:!page.current.app_id
        SettingText {width:parent.width;height:36;theme:page.theme;typeface:page.typeface;text:"Дані програм · відомі шляхи, не розмір пакета";role:"muted"}
        SettingText {width:parent.width;height:visible?implicitHeight+8:0;visible:!!page.manager&&!!page.manager.error;theme:page.theme;typeface:page.typeface;text:page.manager?page.manager.error:"";role:"muted"}
        SettingButton {objectName:"appsRefresh";width:parent.width;height:52;theme:page.theme;typeface:page.typeface;label:page.busy?"Перевіряємо…":"Оновити розміри";enabled:!!page.manager&&!page.busy;onClicked:page.manager.refresh(true)}
    }
    ListView {
        id:list
        objectName:"managedAppsList"
        visible:!page.current.app_id
        anchors.top:header.bottom;anchors.bottom:parent.bottom;anchors.left:parent.left;anchors.right:parent.right
        clip:true;spacing:6;reuseItems:true
        model:page.manager?page.manager.rows:[]
        delegate:Rectangle {
            required property var modelData
            width:ListView.view.width;height:78;radius:12;color:page.theme.colorFor("card")
            AppTile {
                x:10;y:12;tileSize:54;corner:12;tileKind:"app";tileData:modelData
                renderScale:page.renderScale;externalSource:page.iconSources["app:"+modelData.app_id]||""
                clickable:false;asyncAssets:page.theme.asyncAssets
            }
            SettingText {x:76;width:parent.width-270;height:38;theme:page.theme;typeface:page.typeface;text:modelData.name;elide:Text.ElideRight;wrapMode:Text.NoWrap}
            SettingText {x:76;y:36;width:parent.width-270;height:34;theme:page.theme;typeface:page.typeface;role:"muted";text:modelData.kind+(modelData.pinned?" · Dock":"")+(modelData.hidden?" · приховано":"");elide:Text.ElideRight;wrapMode:Text.NoWrap}
            SettingText {x:parent.width-190;width:154;height:78;theme:page.theme;typeface:page.typeface;role:"muted";text:page.bytesText(modelData,"dataBytes");horizontalAlignment:Text.AlignRight;wrapMode:Text.NoWrap;elide:Text.ElideRight}
            SettingText {x:parent.width-26;width:20;height:78;theme:page.theme;typeface:page.typeface;text:"›";role:"muted"}
            TapHandler {enabled:!!page.manager&&!page.manager.destructiveBusy;onTapped:page.manager.select(modelData.app_id)}
            Accessible.role:Accessible.Button
            Accessible.name:modelData.name
        }
    }
    Flickable {
        id:detail
        objectName:"managedAppDetail"
        anchors.fill:parent;visible:!!page.current.app_id
        contentWidth:width;contentHeight:body.height;clip:true;boundsBehavior:Flickable.StopAtBounds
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
                    SettingText {width:parent.width;height:48;theme:page.theme;typeface:page.typeface;metric:theme.typeScale.title1;text:page.current.name||"";elide:Text.ElideRight;wrapMode:Text.NoWrap}
                    SettingText {width:parent.width;height:32;theme:page.theme;typeface:page.typeface;role:"muted";text:page.current.kind||""}
                }
            }
            SettingText {width:parent.width;height:36;theme:page.theme;typeface:page.typeface;text:"Дані: "+page.bytesText(page.current,"dataBytes")+"    Кеш: "+page.bytesText(page.current,"cacheBytes")}
            SettingText {width:parent.width;height:implicitHeight+8;theme:page.theme;typeface:page.typeface;role:"muted";text:"Розмір відомих файлів, без пакетів, посилань і носіїв. Невідомо — якщо немає безпечної повної оцінки."}
            SettingButton {objectName:"managedOpen";width:parent.width;height:52;theme:page.theme;typeface:page.typeface;label:"Відкрити";enabled:!page.busy&&!page.confirmation.kind;onClicked:page.openApp(page.current.app_id)}
            SettingButton {objectName:"managedPin";width:parent.width;height:52;theme:page.theme;typeface:page.typeface;label:page.current.pinned?"Прибрати з Dock":page.current.storedPin?"Прибрати з Dock (замінено вбудованою)":page.current.canPin?"Додати до Dock":"Dock заповнений";enabled:!page.busy&&!page.confirmation.kind&&!!page.current.canPin;onClicked:page.manager.togglePin()}
            SettingButton {objectName:"managedHide";width:parent.width;height:52;theme:page.theme;typeface:page.typeface;visible:!page.current.builtin;label:page.current.hidden?"Показати в меню":"Сховати з меню";enabled:!page.busy&&!page.confirmation.kind&&!!page.current.visibilityAllowed;onClicked:page.manager.toggleHidden()}
            SettingText {width:parent.width;height:implicitHeight+8;theme:page.theme;typeface:page.typeface;role:"muted";visible:!page.current.builtin;text:"Приховування не деінсталює програму, не закриває її та не прибирає з Dock."}
            SettingText {width:parent.width;height:38;theme:page.theme;typeface:page.typeface;metric:theme.typeScale.headline;text:"Дозволи (інформація)"}
            Repeater {
                model:page.permissions(page.current)
                Column {
                    required property var modelData
                    width:body.width
                    SettingText {width:parent.width;height:32;theme:page.theme;typeface:page.typeface;text:modelData.name;metric:theme.typeScale.headline}
                    SettingText {width:parent.width;height:implicitHeight+8;theme:page.theme;typeface:page.typeface;role:"muted";text:modelData.value}
                }
            }
            SettingText {width:parent.width;height:38;theme:page.theme;typeface:page.typeface;metric:theme.typeScale.headline;text:"Сховище"}
            SettingButton {objectName:"managedClearCache";width:parent.width;height:52;theme:page.theme;typeface:page.typeface;role:"criticalFill";label:page.current.canCache?"Очистити кеш…":"Очистити кеш — недоступно";enabled:!page.busy&&!page.confirmation.kind&&!!page.current.canCache;onClicked:page.manager.prepare("cache")}
            SettingButton {objectName:"managedDeleteData";width:parent.width;height:52;theme:page.theme;typeface:page.typeface;role:"criticalFill";label:page.current.canData?"Видалити дані…":"Видалити дані — недоступно";enabled:!page.busy&&!page.confirmation.kind&&!!page.current.canData;onClicked:page.manager.prepare("data")}
            SettingText {width:parent.width;height:implicitHeight+8;theme:page.theme;typeface:page.typeface;role:"muted";text:page.current.canData?"Нотатки з чинного списку переміщуються в системний кошик. Власний кошик Нотаток лишається. Для звільнення місця перевірте кошик окремо.":page.current.canCache?"Видаляється тільки файл відновлюваних курсів. Курси можна отримати знову.":"Немає підтвердженого безпечного способу очищення цих даних."}
            SettingButton {objectName:"managedPackage";width:parent.width;height:52;theme:page.theme;typeface:page.typeface;role:"criticalFill";label:"Видалити програму…";visible:!!page.current.package;enabled:!page.busy&&!page.confirmation.kind;onClicked:page.packageInfo=!page.packageInfo}
            SettingText {width:parent.width;height:visible?implicitHeight+10:0;visible:page.packageInfo;theme:page.theme;typeface:page.typeface;text:"Пакет "+(page.current.package||"")+" — системний помічник ще недоступний. Запит не відправлено. Програму не видалено."}
            SettingText {width:parent.width;height:visible?implicitHeight+12:0;visible:!!page.manager&&!!page.manager.error;theme:page.theme;typeface:page.typeface;text:page.manager?page.manager.error:"";role:"muted"}
            SettingButton {width:parent.width;height:52;theme:page.theme;typeface:page.typeface;label:"Оновити розміри";enabled:!page.busy&&!page.confirmation.kind;onClicked:page.manager.refresh(true)}
        }
    }
    // Overlay blocks every action below until explicit confirmation or cancel.
    Rectangle {
        objectName:"managedConfirmOverlay"
        anchors.fill:parent;visible:!!page.confirmation.kind;color:page.theme.colorFor("backdrop")
        z:20
        MouseArea {anchors.fill:parent}
        Column {
            anchors.centerIn:parent;width:parent.width-64;spacing:18
            SettingText {width:parent.width;theme:page.theme;typeface:page.typeface;metric:theme.typeScale.title1;text:page.confirmation.kind==="data"?"Перемістити нотатки в кошик?":"Безповоротно очистити кеш?"}
            SettingText {width:parent.width;theme:page.theme;typeface:page.typeface;text:(page.confirmation.name||"")+" · файлів: "+(page.confirmation.count||0)+(page.confirmation.kind==="data"?". Можна відновити із системного кошика. Кошик не є резервною копією.":". Лише файл курсів, який можна завантажити знову.")}
            SettingButton {objectName:"managedConfirm";width:parent.width;height:60;theme:page.theme;typeface:page.typeface;role:"criticalFill";filled:true;label:page.confirmation.kind==="data"?"У кошик":"Очистити кеш";enabled:!page.busy;onClicked:page.manager.confirm()}
            SettingButton {objectName:"managedCancel";width:parent.width;height:60;theme:page.theme;typeface:page.typeface;label:"Скасувати";onClicked:page.manager.cancel()}
        }
    }
}
