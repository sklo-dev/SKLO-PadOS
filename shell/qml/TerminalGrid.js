// SPDX-License-Identifier: GPL-2.0-or-later
// Same font string is used for measurement and actual Canvas drawing.
// No Qt objects here; the algorithm can be tested using a synthetic context.
function fontString(pixels, family, bold, italic) {
    return (italic ? "italic " : "") + (bold ? "bold " : "") + pixels + "px '" + family + "'"
}

function measureCell(ctx, pixels, family) {
    let widest = 1
    ctx.save()
    try {
        for (const style of [[false,false],[true,false],[false,true],[true,true]]) {
            ctx.font = fontString(pixels, family, style[0], style[1])
            for (let c=32; c<=126; ++c) {
                const advance=ctx.measureText(String.fromCharCode(c)).width
                if (Number.isFinite(advance)) widest=Math.max(widest,advance)
            }
        }
    } finally { ctx.restore() }
    // Logical integer pixel boundaries in the Canvas backing image;
    // item scaling then applies equally to cursor, text and backgrounds.
    return {step:Math.ceil(widest),widest:widest}
}
