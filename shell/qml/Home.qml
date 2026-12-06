// SPDX-License-Identifier: GPL-2.0-or-later
import QtQuick

Item {
    id: panel
    width: 768
    height: 1024
    required property var settings
    required property var theme
    required property real renderScale
    required property var live
    SvgLabel { anchorX: 384; baselineY: 168; logicalSize: 137.6; weight: 800; tracking: -8; centered: true; color: panel.theme.colorFor("primary"); typeface: panel.settings.font; text: panel.live.clock }
    SvgLabel { anchorX: 384; baselineY: 209.6; logicalSize: 27.2; weight: 400; tracking: 0; centered: true; color: panel.theme.colorFor("date"); typeface: panel.settings.font; text: panel.live.date }
    SvgArt { x: 24; y: 243.2; width: 352; height: 208; artwork: "weather-card"; renderScale: panel.renderScale; theme: panel.theme }
    SvgLabel { anchorX: 51.2; baselineY: 286.4; logicalSize: 20.8; weight: 400; tracking: 0; centered: false; color: panel.theme.colorFor("city"); typeface: panel.settings.font; text: panel.settings.weather.city }
    SvgLabel { anchorX: 48; baselineY: 371.2; logicalSize: 80; weight: 650; tracking: 0; centered: false; color: panel.theme.colorFor("primary"); typeface: panel.settings.font; text: panel.settings.weather.temperature }
    SvgArt { x: 240; y: 268.8; width: 104; height: 99.2; artwork: "weather-symbol"; renderScale: panel.renderScale; theme: panel.theme }
    SvgLabel { anchorX: 51.2; baselineY: 416; logicalSize: 19.2; weight: 400; tracking: 0; centered: false; color: panel.theme.colorFor("muted"); typeface: panel.settings.font; text: panel.settings.weather.description }
    SvgArt { x: 392; y: 243.2; width: 352; height: 208; artwork: "calendar-card"; renderScale: panel.renderScale; theme: panel.theme }
    SvgLabel { anchorX: 419.2; baselineY: 286.4; logicalSize: 20.8; weight: 650; tracking: 0; centered: false; color: panel.theme.colorFor("amber"); typeface: panel.settings.font; text: panel.settings.today.heading }
    SvgLabel { anchorX: 419.2; baselineY: 368; logicalSize: panel.live.today && panel.live.today.day.length > 1 ? 51.2 : 72; weight: 650; tracking: 0; centered: false; color: panel.theme.colorFor("primary"); typeface: panel.settings.font; text: panel.live.today ? panel.live.today.day : "" }
    SvgLabel { anchorX: 481.6; baselineY: 331.2; logicalSize: 22.4; weight: 550; tracking: 0; centered: false; color: panel.theme.colorFor("body"); typeface: panel.settings.font; text: panel.live.today ? panel.live.today.month : "" }
    SvgLabel { anchorX: 481.6; baselineY: 364.8; logicalSize: 19.2; weight: 400; tracking: 0; centered: false; color: panel.theme.colorFor("muted"); typeface: panel.settings.font; text: panel.live.today ? panel.live.today.weekday : "" }
    SvgArt { x: 416; y: 382.4; width: 304; height: 40; artwork: "calendar-details"; renderScale: panel.renderScale; theme: panel.theme }
    SvgLabel { anchorX: 444.8; baselineY: 419.2; logicalSize: 19.2; weight: 400; tracking: 0; centered: false; color: panel.theme.colorFor("city"); typeface: panel.settings.font; text: panel.settings.today.description }
    SvgArt { x: 24; y: 467.2; width: 720; height: 179.2; artwork: "home-card"; renderScale: panel.renderScale; theme: panel.theme }
    SvgLabel { anchorX: 51.2; baselineY: 512; logicalSize: 27.2; weight: 600; tracking: 0; centered: false; color: panel.theme.colorFor("body"); typeface: panel.settings.font; text: panel.settings.home.heading }
    SvgArt { x: 699.2; y: 494.4; width: 17.6; height: 25.6; artwork: "home-chevron"; renderScale: panel.renderScale; theme: panel.theme }
    SvgArt { x: 81.6; y: 524.8; width: 57.6; height: 52.8; artwork: "indicator-1"; renderScale: panel.renderScale; theme: panel.theme }
    SvgLabel { anchorX: 110.4; baselineY: 601.6; logicalSize: 17.6; weight: 400; tracking: 0; centered: true; color: panel.theme.colorFor("muted"); typeface: panel.settings.font; text: panel.settings.home.indicators[0].label }
    SvgLabel { anchorX: 110.4; baselineY: 625.6; logicalSize: 19.2; weight: 600; tracking: 0; centered: true; color: panel.theme.colorFor("body"); typeface: panel.settings.font; text: panel.settings.home.indicators[0].value }
    SvgArt { x: 254.4; y: 524.8; width: 57.6; height: 52.8; artwork: "indicator-2"; renderScale: panel.renderScale; theme: panel.theme }
    SvgLabel { anchorX: 283.2; baselineY: 601.6; logicalSize: 17.6; weight: 400; tracking: 0; centered: true; color: panel.theme.colorFor("muted"); typeface: panel.settings.font; text: panel.settings.home.indicators[1].label }
    SvgLabel { anchorX: 283.2; baselineY: 625.6; logicalSize: 19.2; weight: 600; tracking: 0; centered: true; color: panel.theme.colorFor("body"); typeface: panel.settings.font; text: panel.settings.home.indicators[1].value }
    SvgArt { x: 428.8; y: 524.8; width: 57.6; height: 52.8; artwork: "indicator-3"; renderScale: panel.renderScale; theme: panel.theme }
    SvgLabel { anchorX: 457.6; baselineY: 601.6; logicalSize: 17.6; weight: 400; tracking: 0; centered: true; color: panel.theme.colorFor("muted"); typeface: panel.settings.font; text: panel.settings.home.indicators[2].label }
    SvgLabel { anchorX: 457.6; baselineY: 625.6; logicalSize: 19.2; weight: 600; tracking: 0; centered: true; color: panel.theme.colorFor("body"); typeface: panel.settings.font; text: panel.settings.home.indicators[2].value }
    SvgArt { x: 601.6; y: 524.8; width: 57.6; height: 52.8; artwork: "indicator-4"; renderScale: panel.renderScale; theme: panel.theme }
    SvgLabel { anchorX: 630.4; baselineY: 601.6; logicalSize: 17.6; weight: 400; tracking: 0; centered: true; color: panel.theme.colorFor("muted"); typeface: panel.settings.font; text: panel.settings.home.indicators[3].label }
    SvgLabel { anchorX: 630.4; baselineY: 625.6; logicalSize: 19.2; weight: 600; tracking: 0; centered: true; color: panel.theme.colorFor("body"); typeface: panel.settings.font; text: panel.settings.home.indicators[3].value }
    SvgArt { x: 24; y: 662.4; width: 720; height: 206.4; artwork: "projects-card"; renderScale: panel.renderScale; theme: panel.theme }
    SvgLabel { anchorX: 51.2; baselineY: 707.2; logicalSize: 27.2; weight: 600; tracking: 0; centered: false; color: panel.theme.colorFor("body"); typeface: panel.settings.font; text: panel.settings.projects.heading }
    SvgArt { x: 699.2; y: 689.6; width: 17.6; height: 25.6; artwork: "projects-chevron"; renderScale: panel.renderScale; theme: panel.theme }
    SvgArt { x: 51.2; y: 729.6; width: 153.6; height: 110.4; artwork: "project-tile-1"; renderScale: panel.renderScale; theme: panel.theme }
    Rectangle { x: 65.6; y: 750.4; width: 9.6; height: 9.6; radius: 4.8; antialiasing: true; color: panel.theme.projectColor(panel.settings.projects.items[0].color) }
    SvgLabel { anchorX: 67.2; baselineY: 788.8; logicalSize: 20.8; weight: 600; tracking: 0; centered: false; color: panel.theme.colorFor("body"); typeface: panel.settings.font; text: panel.settings.projects.items[0].name }
    SvgLabel { anchorX: 67.2; baselineY: 816; logicalSize: 16; weight: 400; tracking: 0; centered: false; color: panel.theme.colorFor("muted"); typeface: panel.settings.font; text: panel.settings.projects.items[0].status }
    SvgArt { x: 227.2; y: 729.6; width: 153.6; height: 110.4; artwork: "project-tile-2"; renderScale: panel.renderScale; theme: panel.theme }
    Rectangle { x: 241.6; y: 750.4; width: 9.6; height: 9.6; radius: 4.8; antialiasing: true; color: panel.theme.projectColor(panel.settings.projects.items[1].color) }
    SvgLabel { anchorX: 243.2; baselineY: 788.8; logicalSize: 20.8; weight: 600; tracking: 0; centered: false; color: panel.theme.colorFor("body"); typeface: panel.settings.font; text: panel.settings.projects.items[1].name }
    SvgLabel { anchorX: 243.2; baselineY: 816; logicalSize: 16; weight: 400; tracking: 0; centered: false; color: panel.theme.colorFor("muted"); typeface: panel.settings.font; text: panel.settings.projects.items[1].status }
    SvgArt { x: 403.2; y: 729.6; width: 153.6; height: 110.4; artwork: "project-tile-3"; renderScale: panel.renderScale; theme: panel.theme }
    Rectangle { x: 417.6; y: 750.4; width: 9.6; height: 9.6; radius: 4.8; antialiasing: true; color: panel.theme.projectColor(panel.settings.projects.items[2].color) }
    SvgLabel { anchorX: 419.2; baselineY: 788.8; logicalSize: 20.8; weight: 600; tracking: 0; centered: false; color: panel.theme.colorFor("body"); typeface: panel.settings.font; text: panel.settings.projects.items[2].name }
    SvgLabel { anchorX: 419.2; baselineY: 816; logicalSize: 16; weight: 400; tracking: 0; centered: false; color: panel.theme.colorFor("muted"); typeface: panel.settings.font; text: panel.settings.projects.items[2].status }
    SvgArt { x: 579.2; y: 729.6; width: 153.6; height: 110.4; artwork: "project-tile-4"; renderScale: panel.renderScale; theme: panel.theme }
    Rectangle { x: 593.6; y: 750.4; width: 9.6; height: 9.6; radius: 4.8; antialiasing: true; color: panel.theme.projectColor(panel.settings.projects.items[3].color) }
    SvgLabel { anchorX: 595.2; baselineY: 788.8; logicalSize: 20.8; weight: 600; tracking: 0; centered: false; color: panel.theme.colorFor("body"); typeface: panel.settings.font; text: panel.settings.projects.items[3].name }
    SvgLabel { anchorX: 595.2; baselineY: 816; logicalSize: 16; weight: 400; tracking: 0; centered: false; color: panel.theme.colorFor("muted"); typeface: panel.settings.font; text: panel.settings.projects.items[3].status }
}
