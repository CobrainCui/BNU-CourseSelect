const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const os = require('node:os')
const root=path.resolve(process.argv[2]||'bnu-courses','scripts')
const {chromium}=require(path.join(root,'vendor/playwright-core'))
const {trusted,collect,details,catalog}=require(path.join(root,'browser.cjs'))
const row=(a,n)=>'<table class="el-table__body"><tbody><tr>'+Array.from({length:n},(_,i)=>'<td>'+(a[i]||'')+'</td>').join('')+'</tr></tbody></table>'
async function test() {
  assert(trusted('https://ss.bnu.edu.cn/'))
  assert(!trusted('https://ss.bnu.edu.cn.example.org/'))
  assert(!trusted('http://ss.bnu.edu.cn/'))
  assert(!trusted('invalid'))
  const browser=await chromium.launch({channel:'msedge',headless:true}).catch(()=>chromium.launch({channel:'chrome',headless:true}))
  const out=fs.mkdtempSync(path.join(os.tmpdir(),'bnu-test-'))
  try {
    const p=await browser.newPage({offline:true})
    p.setDefaultTimeout(3000)
    const list='<span>选择收藏课程</span><span>收藏学年学期：2026-2027学年第二学期第1批次</span><div class="jxrwlist">'+
      '<div class="el-table__fixed">'+row([1,'[X01]测试课'],14)+'</div>'+
      '<div class="el-table__body-wrapper">'+row(['','','北京','2'],14)+'</div>'+
      '<div class="el-table__fixed-right">'+row(['<button onclick="document.querySelector(\'.el-dialog__wrapper\').hidden=false">选择</button>'],14)+'</div></div>'
    const d=['','X01','测试课','01','','50','0/0','50','2','','','甲','理论','1周','1周 一[1-2节]']
    const r=row(d,18).replace('</tbody>',row([...d.slice(0,11),'乙','实验','2周','2周 三[3-4节]'],18).match(/<tr>.*<\/tr>/)[0]+'</tbody>')
    const popup='<div hidden class="el-dialog__wrapper"><div class="el-dialog__title">测试课</div><div class="el-table__body-wrapper">'+r+'</div><button class="el-dialog__headerbtn" onclick="this.parentNode.hidden=true">关闭</button></div>'
    await p.setContent(list+popup)
    await collect(p,out,false,()=>true)
    assert.equal(process.exitCode,0)
    assert.equal(JSON.parse(fs.readFileSync(path.join(out,'status.json'))).status,'catalog_only')
    assert.equal(await p.locator('.el-dialog__wrapper').isVisible(),false)
    await p.locator('.el-dialog__wrapper').evaluate(e=>e.hidden=false)
    await collect(p.mainFrame(),out,true,()=>true)
    const result=JSON.parse(fs.readFileSync(path.join(out,'courses.json')))
    assert.deepEqual(result.counts,{courses:1,classes:1,meetings:2,multiple:1,unscheduled:0,missing:0})
    assert.equal(process.exitCode,0)
    await assert.rejects(details(p.locator('.el-dialog__wrapper'),{code:'X02',name:'测试课'}),/不匹配/)
    await p.setContent(list.replace('X01','X02').replace('>1<','>2<'))
    await assert.rejects(catalog(p),/错位/)
    console.log('offline UI tests OK')
  } finally {await browser.close();fs.rmSync(out,{recursive:true,force:true})}
}
test().catch(e=>{console.error(e);process.exitCode=1})
