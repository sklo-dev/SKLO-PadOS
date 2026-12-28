// SPDX-License-Identifier: GPL-2.0-or-later
import QtQuick

// Draw paths rather than rely on emoji or symbol glyphs missing on the tablet.
Canvas {
    id: icon
    required property var theme
    required property string glyph
    onGlyphChanged:requestPaint()
    Connections {target:icon.theme; function onBlendChanged(){icon.requestPaint()}}
    onPaint: {
        const c=getContext("2d")
        c.clearRect(0,0,width,height)
        c.save();c.scale(width/32,height/36)
        c.strokeStyle=theme.accent;c.fillStyle=theme.accent
        c.lineWidth=2.2;c.lineCap="round";c.lineJoin="round"
        function line(points){c.beginPath();c.moveTo(points[0][0],points[0][1]);for(let i=1;i<points.length;i++)c.lineTo(points[i][0],points[i][1]);c.stroke()}
        function arc(x,y,r,start,end){c.beginPath();c.arc(x,y,r,start,end);c.stroke()}
        function dot(x,y,r){c.beginPath();c.arc(x,y,r,0,Math.PI*2);c.fill()}
        switch(glyph){
        case "airplane":
            line([[16,4],[16,31]]);line([[4,21],[16,11],[28,21]]);line([[10,30],[16,26],[22,30]])
            break
        case "wifi":
            arc(16,25,15,Math.PI*1.25,Math.PI*1.75)
            arc(16,25,10,Math.PI*1.25,Math.PI*1.75)
            arc(16,25,5,Math.PI*1.25,Math.PI*1.75);dot(16,25,1.8)
            break
        case "bluetooth":
            line([[7,10],[24,26],[16,32],[16,4],[24,10],[7,26]])
            break
        case "power":
            arc(16,19,12,-Math.PI*.26,Math.PI*1.26)
            line([[16,3],[16,17]])
            break
        case "programs":
            for(let y=8;y<=20;y+=12)for(let x=6;x<=18;x+=12)c.strokeRect(x,y,9,9)
            break
        case "datetime":
            arc(16,18,12,0,Math.PI*2);line([[16,10],[16,18],[22,22]])
            break
        case "keyboard":
            c.strokeRect(3,8,26,20)
            for(let y=13;y<=19;y+=6)for(let x=7;x<=25;x+=6)dot(x,y,1.2)
            line([[9,24],[23,24]])
            break
        case "lock":
            arc(16,14,8,Math.PI,0);line([[8,14],[8,17]]);line([[24,14],[24,17]])
            c.fillRect(4,17,24,16)
            c.fillStyle=theme.surface;c.fillRect(15,22,3,7)
            break
        case "volume":
            line([[4,14],[10,14],[17,7],[17,29],[10,22],[4,22],[4,14]])
            arc(17,18,7,-Math.PI/3,Math.PI/3);arc(17,18,12,-Math.PI/3,Math.PI/3)
            break
        case "status":
            c.strokeRect(3,7,26,22);line([[4,14],[28,14]])
            dot(8,10.5,1.1);dot(12,10.5,1.1);line([[20,10.5],[25,10.5]])
            break
        case "display":
            arc(16,18,6,0,Math.PI*2)
            for(let a=0;a<8;a++){const x=Math.cos(a*Math.PI/4),y=Math.sin(a*Math.PI/4);line([[16+x*10,18+y*10],[16+x*13,18+y*13]])}
            break
        case "battery":
            c.strokeRect(6,8,20,24);line([[12,5],[20,5]]);c.fillRect(10,19,12,9)
            break
        case "gestures":
            arc(15,10,6,Math.PI,Math.PI*2)
            line([[12,21],[12,10],[17,10],[17,20],[20,17],[24,20],[24,27],[20,32],[12,32],[5,23],[7,20],[12,24]])
            break
        }
        c.restore()
    }
}
