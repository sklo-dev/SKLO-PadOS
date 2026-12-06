// SPDX-License-Identifier: GPL-2.0-or-later
import QtQuick

Item {
    id: panel
    width: 768; height: 1024
    required property var settings
    required property var theme
    required property real renderScale
    required property var live
    readonly property var type: theme.typeScale
    readonly property real cardInset: 16
    // Explicit display-clock exception to the standard Dynamic Type scale.
    SvgLabel {
        objectName: "homeClock"
        anchorX: 384; baselineY: 163
        metric: panel.type.largeTitle; logicalSize: 120; rowHeight: 144
        weight: 800; tracking: -6.9; centered: true
        color: panel.theme.colorFor("primary"); typeface: panel.settings.font; text: panel.live.clock
    }
    SvgLabel {
        objectName: "homeDate"
        anchorX: 384; baselineY: 200; metric: panel.type.title2; centered: true
        color: panel.theme.colorFor("date"); typeface: panel.settings.font; text: panel.live.date
    }
    WidgetCard { objectName: "weatherCard"; id: weatherCard; x: 66; y: 240; width: 306; height: 141; theme: panel.theme }
    SvgLabel { anchorX: 82; baselineY: 273; maxWidth: weatherCard.x + weatherCard.width - panel.cardInset - anchorX; metric: panel.type.headline; centered: false; color: panel.theme.colorFor("city"); typeface: panel.settings.font; text: panel.settings.weather.city }
    SvgLabel { anchorX: 82; baselineY: 329; maxWidth: weatherSymbol.x - 4 - anchorX; metric: panel.type.largeTitle; weight: 600; centered: false; color: panel.theme.colorFor("primary"); typeface: panel.settings.font; text: panel.settings.weather.temperature }
    SvgArt { id: weatherSymbol; x: 288; y: 276; width: 68; height: 64.861538; artwork: "weather-symbol"; renderScale: panel.renderScale; theme: panel.theme }
    SvgLabel { anchorX: 82; baselineY: 361; maxWidth: weatherCard.x + weatherCard.width - panel.cardInset - anchorX; metric: panel.type.footnote; centered: false; color: panel.theme.colorFor("muted"); typeface: panel.settings.font; text: panel.settings.weather.description }

    WidgetCard { objectName: "calendarCard"; id: calendarCard; x: 396; y: 240; width: 306; height: 141; theme: panel.theme }
    SvgLabel { anchorX: 412; baselineY: 273; maxWidth: calendarCard.x + calendarCard.width - panel.cardInset - anchorX; metric: panel.type.headline; centered: false; color: panel.theme.colorFor("amber"); typeface: panel.settings.font; text: panel.settings.today.heading }
    SvgLabel { objectName: "calendarDay"; anchorX: 412; baselineY: 329; maxWidth: calendarMonth.anchorX - 4 - anchorX; metric: panel.type.largeTitle; weight: 600; centered: false; color: panel.theme.colorFor("primary"); typeface: panel.settings.font; text: panel.live.today ? panel.live.today.day : "" }
    SvgLabel { id: calendarMonth; objectName: "calendarMonth"; anchorX: 478; baselineY: 306; maxWidth: calendarCard.x + calendarCard.width - panel.cardInset - anchorX; metric: panel.type.headline; centered: false; color: panel.theme.colorFor("body"); typeface: panel.settings.font; text: panel.live.today ? panel.live.today.month : "" }
    SvgLabel { anchorX: 478; baselineY: 329; maxWidth: calendarCard.x + calendarCard.width - panel.cardInset - anchorX; metric: panel.type.footnote; centered: false; color: panel.theme.colorFor("muted"); typeface: panel.settings.font; text: panel.live.today ? panel.live.today.weekday : "" }
    Rectangle { x: 412; y: 338; width: 274; height: 1; color: panel.theme.widgetLine }
    Rectangle { x: 412; y: 352; width: 6; height: 6; radius: 3; color: panel.theme.colorFor("amber"); antialiasing: true }
    SvgLabel { anchorX: 430; baselineY: 361; maxWidth: calendarCard.x + calendarCard.width - panel.cardInset - anchorX; metric: panel.type.footnote; centered: false; color: panel.theme.colorFor("city"); typeface: panel.settings.font; text: panel.settings.today.description }

    WidgetCard { objectName: "homeCard"; id: homeCard; x: 66; y: 405; width: 636; height: 141; theme: panel.theme }
    SvgLabel { anchorX: 82; baselineY: 438; maxWidth: homeChevron.x - 4 - anchorX; metric: panel.type.headline; centered: false; color: panel.theme.colorFor("body"); typeface: panel.settings.font; text: panel.settings.home.heading }
    SvgArt { id: homeChevron; x: 674; y: 422; width: 11; height: 16; artwork: "home-chevron"; renderScale: panel.renderScale; theme: panel.theme }
    Repeater {
        model: panel.settings.home.indicators
        Item {
            id: indicator
            required property int index
            required property var modelData
            x: 82 + index * 150.75; y: 446; width: 150.75; height: 80
            SvgArt { x: (indicator.width-36)/2; y: 0; width: 36; height: 33; artwork: "indicator-" + (indicator.index+1); renderScale: panel.renderScale; theme: panel.theme }
            SvgLabel { anchorX: indicator.width/2; baselineY: 57; maxWidth: indicator.width - 4; metric: panel.type.footnote; centered: true; color: panel.theme.colorFor("muted"); typeface: panel.settings.font; text: indicator.modelData.label }
            SvgLabel { anchorX: indicator.width/2; baselineY: 80; maxWidth: indicator.width - 4; metric: panel.type.headline; centered: true; color: panel.theme.colorFor("body"); typeface: panel.settings.font; text: indicator.modelData.value }
        }
    }

    WidgetCard { objectName: "projectsCard"; id: projectsCard; x: 66; y: 570; width: 636; height: 306; theme: panel.theme }
    SvgLabel { anchorX: 82; baselineY: 603; maxWidth: projectsChevron.x - 4 - anchorX; metric: panel.type.headline; centered: false; color: panel.theme.colorFor("body"); typeface: panel.settings.font; text: panel.settings.projects.heading }
    SvgArt { id: projectsChevron; x: 674; y: 587; width: 11; height: 16; artwork: "projects-chevron"; renderScale: panel.renderScale; theme: panel.theme }
    Repeater {
        model: panel.settings.projects.items
        Rectangle {
            id: project
            objectName: "projectCard"
            required property int index
            required property var modelData
            x: 82 + (index%2)*313.5; y: 622 + Math.floor(index/2)*131
            width: 289.5; height: 107; radius: 10
            color: panel.theme.projectFill; antialiasing: true
            Rectangle { x: 16; y: 16; width: 8; height: 8; radius: 4; color: panel.theme.projectColor(project.modelData.color); antialiasing: true }
            SvgLabel { anchorX: 16; baselineY: 58; maxWidth: project.width - 2*panel.cardInset; metric: panel.type.headline; centered: false; color: panel.theme.colorFor("body"); typeface: panel.settings.font; text: project.modelData.name }
            SvgLabel { anchorX: 16; baselineY: 81; maxWidth: project.width - 2*panel.cardInset; metric: panel.type.body; centered: false; color: panel.theme.colorFor("muted"); typeface: panel.settings.font; text: project.modelData.status }
        }
    }
}
