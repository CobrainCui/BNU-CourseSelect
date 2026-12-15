'use strict'
const assert=require('node:assert/strict')
const path=require('node:path')
const root=path.resolve(process.argv[2],'scripts')
const {chromium}=require(path.join(root,'vendor/playwright-core'))
const {collect}=require(path.join(root,'browser.cjs'))
const payload=n=>({success:1,error:0,code:200,data:{kclist:[{kcdm:'A'+n,kcmc:'Sample',jxjhid:'p'+n,pkid:'id'+n,skbh:'01',skbjdm:'A'+n+'-01',cdmc:'1周'}]}})
async function run(){
 const b=await chromium.launch({channel:'msedge',headless:true})
 try{
  for(const allowed of [[9,171],[]]){
   const ctx=await b.newContext({offline:true,serviceWorkers:'block'})
   const p=await ctx.newPage()
   await ctx.route('**/*',r=>r.fulfill({contentType:'text/html',body:'<body></body>'}),{times:1})
   await p.goto('https://fixture.invalid')
   await p.evaluate(allowed=>{
    window.clicks=[]
    const table=(cl,values)=>'<div class="'+cl+'"><table class="el-table__body"><tbody>'+values.map(a=>'<tr>'+Array.from({length:14},(_,i)=>'<td>'+(a[i]||'')+'</td>').join('')+'</tr>').join('')+'</tbody></table></div>'
    const range=Array.from({length:172},(_,i)=>i)
    document.body.innerHTML='<span>选择收藏课程</span><span>收藏学年学期：2026年第二学期</span><div class="jxrwlist">'+table('el-table__fixed',range.map(i=>[i+1,'[A'+i+']Sample']))+table('el-table__body-wrapper',range.map(i=>['','','',2,'','','','','','',i<9?'X':'']))+table('el-table__fixed-right',range.map(i=>[...Array(13),'<button type="button">'+(allowed.includes(i)?'选 择':'确认选择')+'</button>']))+'</div>'
    document.querySelectorAll('button').forEach((btn,i)=>btn.onclick=async()=>{
     window.clicks.push(i)
     await (await fetch('/www/zy/xsxk/xk_xklist_xq?jxjhid=p'+i)).json()
     const box=document.createElement('div')
     box.className='el-dialog__wrapper'
     box.innerHTML='<span class="el-dialog__title">Sample</span>'+table('el-table__body-wrapper',[['','A'+i,'','01']])+'<button type="button" class="el-dialog__headerbtn" aria-label="Close">X</button>'
     box.querySelector('button').onclick=()=>box.remove()
     document.body.append(box)
    })
   },allowed)
   const intercept=ctx.route.bind(ctx),requests=[]
   ctx.route=(glob,fn)=>intercept(glob,r=>{
    const n=Number(new URL(r.request().url()).searchParams.get('jxjhid').slice(1))
    const deliver=r.fulfill.bind(r)
    r.fetch=async()=>{requests.push([n,Date.now()]);return {status:()=>200,dispose:async()=>{}}}
    r.fulfill=()=>deliver({json:payload(n)})
    return fn(r)
   })
   await ctx.newPage()
   const res=await collect(p.mainFrame(),()=>{},'batch',()=>true)
   assert.deepEqual(await p.evaluate(()=>window.clicks),allowed)
   assert.deepEqual(requests.map(a=>a[0]),allowed)
   if(allowed.length)assert(requests[1][1]-requests[0][1]>=3000)
   assert.equal(res.details,allowed.length)
   assert.equal(res.listed,9)
   assert.equal(res.skipped.unrecognized_button,172-allowed.length)
   assert.equal(res.status,'partial')
   await ctx.close()
   console.log('172 rows OK, reads:',res.details)
  }
 }finally{await b.close()}
}
run().catch(e=>{console.error(e);process.exitCode=1})
