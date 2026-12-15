const assert=require('node:assert/strict'),path=require('node:path')
const root=path.resolve(process.argv[2],'scripts')
const {live}=require(path.join(root,'browser.cjs'))
const {chromium}=require(path.join(root,'vendor/playwright-core'))
;(async()=>{
 const b=await chromium.launch({channel:'msedge',headless:true})
 try{
  for(const action of ['no','close','catalog','yes','auto','write','main','duplicate','submit']){
   const c=await b.newContext({offline:true,serviceWorkers:'block'})
   let requests=0,data,reads=0
   const fixture=['auto','write','main','duplicate','submit'].includes(action)
   await c.route('**/*',async r=>{
     requests++
     assert.equal(r.request().method(),'GET')
     const rows=a=>'<table class="el-table__body"><tbody><tr>'+Array.from({length:14},(_,i)=>'<td>'+(a[i]||'')+'</td>').join('')+'</tr></tbody></table>'
     const endpoint=['auto','main'].includes(action)?'xk_xklist_xq':'submit'
     const actionButton='<button type="'+(action==='submit'?'submit':'button')+'">选择</button>'
     const entryOriginal='<div class="el-table__fixed-right">'+rows([...Array(13),'<button type="button" class="el-button--mini el-button--text">查看教学班</button>'])+'</div>'
     const entry=action==='main'?'':action==='duplicate'||action==='submit'?'<div class="el-table__fixed-right">'+rows([...Array(13),actionButton.repeat(action==='duplicate'?2:1)])+'</div>':entryOriginal
     const modal='<div hidden class="el-dialog__wrapper"><span class="el-dialog__title">课程</span><div class="el-table__body-wrapper">'+rows(['','ABC','课程','01'])+'</div><button type="button" aria-label="Close" class="el-dialog__headerbtn" onclick="this.parentNode.hidden=true">x</button></div><script>document.querySelector("button").onclick=async()=>{await (await fetch("/www/zy/xsxk/'+endpoint+'?jxjhid=p1")).json();document.querySelector(".el-dialog__wrapper").hidden=false}</script>'
     await r.fulfill({contentType:'text/html;charset=utf-8',body:'<span>选择收藏课程</span><span>收藏学年学期：2026学年第二学期</span><aside>PRIVATE</aside><div class="jxrwlist"><div class="el-table__fixed">'+rows([1,'[ABC]课程'])+'</div><div class="el-table__body-wrapper">'+rows(['','','PRIVATE',2,'PRIVATE','专业','','PRIVATE','PRIVATE','','PRIVATE','PRIVATE','PRIVATE',action==='main'?actionButton:''])+'</div>'+(fixture?entry:'')+'</div>'+(fixture?modal:'')})
   })
   // Offline context only. Replace transport to guarantee no upstream request.
   const route=c.route.bind(c)
   c.route=(pattern,handler)=>route(pattern,r=>{
     const fulfill=r.fulfill.bind(r)
     r.fetch=async()=>{reads++;return {status:()=>200,dispose:async()=>{}}}
     r.fulfill=()=>fulfill({json:{success:1,error:0,code:200,data:{kclist:[{kcdm:'ABC',kcmc:'课程',jxjhid:'p1',pkid:'x',skbh:'01',skbjdm:'ABC-01',cdmc:'1周'}]}}})
     return handler(r)
   })
   const tab=c.waitForEvent('page')
   const task=live(c,x=>{data=x},false).then(()=>true,()=>false)
   const p=await tab
   await p.waitForSelector('#yes')
   assert.equal(requests,0)
   await p.evaluate(()=>document.querySelector('#yes').click())
   assert.equal(requests,0)
   if(action==='close')await p.close()
   else await p.click('#'+(fixture?'yes':action))
   assert.equal(await task,fixture||['catalog','yes'].includes(action))
   assert.equal(requests,fixture||['catalog','yes'].includes(action)?1:0)
   assert.equal(reads,['auto','main'].includes(action)?1:0)
   if(fixture)assert.equal(data.result.status,['auto','main'].includes(action)?'full':'partial')
   if(action==='catalog')assert.equal(data.result.status,'catalog_only')
   if(action==='yes')assert.equal(data.result.status,'partial')
   if(action==='duplicate')assert.equal(data.result.reason,'ambiguous_action')
   if(action==='submit')assert.equal(data.result.reason,'unsafe_action')
   if(data)assert(!JSON.stringify(data).includes('PRIVATE'))
   await c.close()
  }
  for(const mode of [true,'batch','pilot'])await assert.rejects(live({},()=>{},mode),/catalog_only/)
  process.exitCode=0
  console.log('offline authorization tests passed')
 } finally {await b.close()}
})().catch(e=>{console.error(e);process.exitCode=1})
