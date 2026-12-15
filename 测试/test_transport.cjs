'use strict'
const assert=require('node:assert/strict')
const http=require('node:http')
const {chromium}=require('../bnu-courses/scripts/vendor/playwright-core')
const {batch}=require('../bnu-courses/scripts/batch.cjs')
const pageBody='<span>收藏学年学期：test-term</span><div class="jxrwlist"><div class="el-table__fixed"><table class="el-table__body"><tr><td>1</td><td>[AB]ABC</td></tr></table></div><div class="el-table__fixed-right"><table class="el-table__body"><tr>'+ '<td></td>'.repeat(13)+'<td><button class="el-button--mini el-button--text" type="button">选择</button></td></tr></table></div></div><div hidden class="el-dialog__wrapper"><span class="el-dialog__title">ABC</span><div class="el-table__body-wrapper"><table class="el-table__body"><tr><td></td><td>AB</td><td>ABC</td><td>01</td></tr></table></div><button type="button" aria-label="Close" class="el-dialog__headerbtn" onclick="this.parentNode.hidden=true">x</button></div><script>document.querySelector("button").onclick=async()=>{await (await fetch("/www/zy/xsxk/xk_xklist_xq?jxjhid=p1")).json();document.querySelector(".el-dialog__wrapper").hidden=false}</script>'
async function run(){
  let requests=[],status=200
  const server=http.createServer((req,res)=>{
    const url=new URL(req.url,'http://localhost')
    if(url.pathname==='/'){res.setHeader('Content-Type','text/html;charset=utf-8');return res.end(pageBody)}
    if(url.pathname==='/favicon.ico'){res.writeHead(204);return res.end()}
    requests.push(url.pathname)
    if(status===302){res.writeHead(302,{Location:'/unexpected'});return res.end()}
    res.writeHead(status,{'Content-Type':'application/json'})
    res.end(JSON.stringify({success:1,error:0,code:200,data:{kclist:[{kcdm:'AB',kcmc:'ABC',jxjhid:'p1',pkid:'x',skbh:'01',skbjdm:'AB-01',cdmc:'1周'}]}}))
  })
  await new Promise(resolve=>server.listen(0,'127.0.0.1',resolve))
  let browser
  try {
    browser=await chromium.launch({channel:'msedge',headless:true})
    for(const test of [200,302,429]){
      status=test;requests=[]
      const p=await browser.newPage({serviceWorkers:'block'})
      p.setDefaultTimeout(2500)
      await p.goto('http://127.0.0.1:'+server.address().port+'/')
      await p.waitForLoadState('networkidle')
      const data={term:'test-term',courses:[{name:'ABC',code:'AB',classes:{}}]}
      let done=0
      const attempt=batch(p.mainFrame(),data,()=>true,()=>done++)
      if(status===200)await attempt
      else await assert.rejects(attempt,/detail_request_failed/)
      assert.equal(done,status===200?1:0)
      assert.deepEqual(requests,['/www/zy/xsxk/xk_xklist_xq'])
      await p.close()
      console.log(test,'OK')
    }
  }finally{await browser?.close();server.close()}
}
run().catch(e=>{console.error(e);process.exitCode=1})

