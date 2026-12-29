// SPDX-License-Identifier: GPL-2.0-or-later
// Optional host-only test: node shell/tests/test_terminal_grid.js.
// No Node dependency in the deployed shell.
const assert=require("node:assert/strict")
const fs=require("node:fs")
const vm=require("node:vm")
const path=require("node:path")
const code=fs.readFileSync(path.join(__dirname,"../qml/TerminalGrid.js"),"utf8")
const metrics=vm.runInNewContext(code+"\n;({measureCell,fontString})")
function context(width) {
    return {
        font:"original",stack:[],count:0,
        save(){this.stack.push(this.font)},
        restore(){this.font=this.stack.pop()},
        measureText(text){this.count++;return {width:width(this.font,text)}}
    }
}
const family="DejaVu Sans Mono"
let count=0
function test(name,fn){fn();count++;console.log("PASS "+name)}
test("same explicit font string for all styles",()=>{
    assert.equal(metrics.fontString(18,family,false,false),"18px 'DejaVu Sans Mono'")
    assert.equal(metrics.fontString(18,family,true,true),"italic bold 18px 'DejaVu Sans Mono'")
})
test("Canvas wider than QML FontMetrics regression",()=>{
    const oldStep=10.4
    const ctx=context(()=>12.6)
    const result=metrics.measureCell(ctx,18,family)
    assert(oldStep<12.6) // previous per-character origins overlap
    assert.equal(result.step,13)
    assert.equal(result.widest,12.6)
    assert(result.step>=12.6)
    assert.equal(ctx.font,"original")
    assert.equal(ctx.count,380)
})
test("bold/italic and variable glyph width",()=>{
    const ctx=context((font,ch)=>font.startsWith("italic bold")&&ch==="W"?19.2:11)
    assert.equal(metrics.measureCell(ctx,18,family).step,20)
})
test("exact integer remains unchanged",()=>{
    assert.equal(metrics.measureCell(context(()=>12),18,family).step,12)
})
test("sizes and simulated scaling preserve disjoint advances",()=>{
    for(const scale of [1,2,1.5])for(let size=12;size<=30;size++){
        const w=size*.602+scale*.17
        const step=metrics.measureCell(context(()=>w),size,family).step
        for(let col=0;col<160;col++)
            assert((col*step+w)*scale<=(col+1)*step*scale+1e-8)
    }
})
test("context restored on measurement failure",()=>{
    const ctx=context(()=>{throw Error("fixture")})
    assert.throws(()=>metrics.measureCell(ctx,18,family),/fixture/)
    assert.equal(ctx.font,"original")
})
console.log(count+" tests passed")
