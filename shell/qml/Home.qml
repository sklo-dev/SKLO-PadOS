// SPDX-License-Identifier: GPL-2.0-or-later
import QtQuick

Item {
    id: panel
    width: 480
    height: 640
    required property var settings
    required property real renderScale
    SvgLabel { anchorX: 240; baselineY: 105; logicalSize: 86; weight: 800; tracking: -5; centered: true; color: "#F2F6F5"; typeface: panel.settings.font; text: panel.settings.clock }
    SvgLabel { anchorX: 240; baselineY: 131; logicalSize: 17; weight: 400; tracking: 0; centered: true; color: "#C5D5DA"; typeface: panel.settings.font; text: panel.settings.date }
    SvgArt { x: 15; y: 152; width: 220; height: 130; artwork: "weather-card"; renderScale: panel.renderScale }
    SvgLabel { anchorX: 32; baselineY: 179; logicalSize: 13; weight: 400; tracking: 0; centered: false; color: "#D1DFE3"; typeface: panel.settings.font; text: panel.settings.weather.city }
    SvgLabel { anchorX: 30; baselineY: 232; logicalSize: 50; weight: 650; tracking: 0; centered: false; color: "#F2F6F5"; typeface: panel.settings.font; text: panel.settings.weather.temperature }
    SvgArt { x: 150; y: 168; width: 65; height: 62; artwork: "weather-symbol"; renderScale: panel.renderScale }
    SvgLabel { anchorX: 32; baselineY: 260; logicalSize: 12; weight: 400; tracking: 0; centered: false; color: "#B9CED5"; typeface: panel.settings.font; text: panel.settings.weather.description }
    SvgArt { x: 245; y: 152; width: 220; height: 130; artwork: "calendar-card"; renderScale: panel.renderScale }
    SvgLabel { anchorX: 262; baselineY: 179; logicalSize: 13; weight: 650; tracking: 0; centered: false; color: "#EAC17A"; typeface: panel.settings.font; text: panel.settings.today.heading }
    SvgLabel { anchorX: 262; baselineY: 230; logicalSize: 45; weight: 650; tracking: 0; centered: false; color: "#F2F6F5"; typeface: panel.settings.font; text: panel.settings.today.day }
    SvgLabel { anchorX: 301; baselineY: 207; logicalSize: 14; weight: 550; tracking: 0; centered: false; color: "#EDF4F4"; typeface: panel.settings.font; text: panel.settings.today.month }
    SvgLabel { anchorX: 301; baselineY: 228; logicalSize: 12; weight: 400; tracking: 0; centered: false; color: "#B9CED5"; typeface: panel.settings.font; text: panel.settings.today.weekday }
    SvgArt { x: 260; y: 239; width: 190; height: 25; artwork: "calendar-details"; renderScale: panel.renderScale }
    SvgLabel { anchorX: 278; baselineY: 262; logicalSize: 12; weight: 400; tracking: 0; centered: false; color: "#D1DFE3"; typeface: panel.settings.font; text: panel.settings.today.description }
    SvgArt { x: 15; y: 292; width: 450; height: 112; artwork: "home-card"; renderScale: panel.renderScale }
    SvgLabel { anchorX: 32; baselineY: 320; logicalSize: 17; weight: 600; tracking: 0; centered: false; color: "#EDF4F4"; typeface: panel.settings.font; text: panel.settings.home.heading }
    SvgArt { x: 437; y: 309; width: 11; height: 16; artwork: "home-chevron"; renderScale: panel.renderScale }
    SvgArt { x: 51; y: 328; width: 36; height: 33; artwork: "indicator-1"; renderScale: panel.renderScale }
    SvgLabel { anchorX: 69; baselineY: 376; logicalSize: 11; weight: 400; tracking: 0; centered: true; color: "#B9CED5"; typeface: panel.settings.font; text: panel.settings.home.indicators[0].label }
    SvgLabel { anchorX: 69; baselineY: 391; logicalSize: 12; weight: 600; tracking: 0; centered: true; color: "#EDF4F4"; typeface: panel.settings.font; text: panel.settings.home.indicators[0].value }
    SvgArt { x: 159; y: 328; width: 36; height: 33; artwork: "indicator-2"; renderScale: panel.renderScale }
    SvgLabel { anchorX: 177; baselineY: 376; logicalSize: 11; weight: 400; tracking: 0; centered: true; color: "#B9CED5"; typeface: panel.settings.font; text: panel.settings.home.indicators[1].label }
    SvgLabel { anchorX: 177; baselineY: 391; logicalSize: 12; weight: 600; tracking: 0; centered: true; color: "#EDF4F4"; typeface: panel.settings.font; text: panel.settings.home.indicators[1].value }
    SvgArt { x: 268; y: 328; width: 36; height: 33; artwork: "indicator-3"; renderScale: panel.renderScale }
    SvgLabel { anchorX: 286; baselineY: 376; logicalSize: 11; weight: 400; tracking: 0; centered: true; color: "#B9CED5"; typeface: panel.settings.font; text: panel.settings.home.indicators[2].label }
    SvgLabel { anchorX: 286; baselineY: 391; logicalSize: 12; weight: 600; tracking: 0; centered: true; color: "#EDF4F4"; typeface: panel.settings.font; text: panel.settings.home.indicators[2].value }
    SvgArt { x: 376; y: 328; width: 36; height: 33; artwork: "indicator-4"; renderScale: panel.renderScale }
    SvgLabel { anchorX: 394; baselineY: 376; logicalSize: 11; weight: 400; tracking: 0; centered: true; color: "#B9CED5"; typeface: panel.settings.font; text: panel.settings.home.indicators[3].label }
    SvgLabel { anchorX: 394; baselineY: 391; logicalSize: 12; weight: 600; tracking: 0; centered: true; color: "#EDF4F4"; typeface: panel.settings.font; text: panel.settings.home.indicators[3].value }
    SvgArt { x: 15; y: 414; width: 450; height: 129; artwork: "projects-card"; renderScale: panel.renderScale }
    SvgLabel { anchorX: 32; baselineY: 442; logicalSize: 17; weight: 600; tracking: 0; centered: false; color: "#EDF4F4"; typeface: panel.settings.font; text: panel.settings.projects.heading }
    SvgArt { x: 437; y: 431; width: 11; height: 16; artwork: "projects-chevron"; renderScale: panel.renderScale }
    SvgArt { x: 32; y: 456; width: 96; height: 69; artwork: "project-tile-1"; renderScale: panel.renderScale }
    Rectangle { x: 41; y: 469; width: 6; height: 6; radius: 3; antialiasing: true; color: panel.settings.projects.items[0].color }
    SvgLabel { anchorX: 42; baselineY: 493; logicalSize: 13; weight: 600; tracking: 0; centered: false; color: "#EDF4F4"; typeface: panel.settings.font; text: panel.settings.projects.items[0].name }
    SvgLabel { anchorX: 42; baselineY: 510; logicalSize: 10; weight: 400; tracking: 0; centered: false; color: "#B9CED5"; typeface: panel.settings.font; text: panel.settings.projects.items[0].status }
    SvgArt { x: 142; y: 456; width: 96; height: 69; artwork: "project-tile-2"; renderScale: panel.renderScale }
    Rectangle { x: 151; y: 469; width: 6; height: 6; radius: 3; antialiasing: true; color: panel.settings.projects.items[1].color }
    SvgLabel { anchorX: 152; baselineY: 493; logicalSize: 13; weight: 600; tracking: 0; centered: false; color: "#EDF4F4"; typeface: panel.settings.font; text: panel.settings.projects.items[1].name }
    SvgLabel { anchorX: 152; baselineY: 510; logicalSize: 10; weight: 400; tracking: 0; centered: false; color: "#B9CED5"; typeface: panel.settings.font; text: panel.settings.projects.items[1].status }
    SvgArt { x: 252; y: 456; width: 96; height: 69; artwork: "project-tile-3"; renderScale: panel.renderScale }
    Rectangle { x: 261; y: 469; width: 6; height: 6; radius: 3; antialiasing: true; color: panel.settings.projects.items[2].color }
    SvgLabel { anchorX: 262; baselineY: 493; logicalSize: 13; weight: 600; tracking: 0; centered: false; color: "#EDF4F4"; typeface: panel.settings.font; text: panel.settings.projects.items[2].name }
    SvgLabel { anchorX: 262; baselineY: 510; logicalSize: 10; weight: 400; tracking: 0; centered: false; color: "#B9CED5"; typeface: panel.settings.font; text: panel.settings.projects.items[2].status }
    SvgArt { x: 362; y: 456; width: 96; height: 69; artwork: "project-tile-4"; renderScale: panel.renderScale }
    Rectangle { x: 371; y: 469; width: 6; height: 6; radius: 3; antialiasing: true; color: panel.settings.projects.items[3].color }
    SvgLabel { anchorX: 372; baselineY: 493; logicalSize: 13; weight: 600; tracking: 0; centered: false; color: "#EDF4F4"; typeface: panel.settings.font; text: panel.settings.projects.items[3].name }
    SvgLabel { anchorX: 372; baselineY: 510; logicalSize: 10; weight: 400; tracking: 0; centered: false; color: "#B9CED5"; typeface: panel.settings.font; text: panel.settings.projects.items[3].status }
}
