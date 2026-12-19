'use strict'
const fs=require('node:fs')
const path=require('node:path')
const assert=require('node:assert/strict')
const {batch}=require('./batch.cjs')
const {catalog}=require('./browser.cjs')

function generated(){
  const items=[]
  for(let i=1;i<=171;i++){
    const course={kcdm:'TEST'+i,kcmc:'样本'+i,jxjhid:'p'+i,zxf:2}
    const rows=[1,2].flatMap(n=>[1,2].map(w=>({...course,pkid:i+'-'+n,skbh:String(n),
      skbjdm:course.kcdm+'-'+n,cdmc:w+'周 二[3-4节]',jsxm:'甲'})))
    items.push({course,payload:{success:1,error:0,code:200,data:{kclist:rows}}})
  }
  return items
}
function history(dir){
  const read=f=>JSON.parse(fs.readFileSync(path.join(dir,f),'utf8').replace(/^\uFEFF/,''))
  const byId=new Map()
  for(const name of fs.readdirSync(path.join(dir,'captured')).filter(x=>x.endsWith('.txt'))){
    const payload=read(path.join('captured',name))
    const k=payload.data.kclist[0]?.jxjhid
    if(!k)continue
    if(byId.has(k))assert.deepEqual(payload.data.kclist,byId.get(k).data.kclist)
    byId.set(k,{success:payload.success,error:payload.error,code:payload.code,
      data:{kclist:payload.data.kclist,kxrs_dict:payload.data.kxrs_dict}})
  }
  return read('api_courses.json').jhkc.map(course=>({course,payload:byId.get(course.jxjhid)}))
}
async function simulate(browser,items,fault,progress){
  const ctx=await browser.newContext({offline:true,serviceWorkers:'block'})
  let calls=0,done=0
  try{
    const p=await ctx.newPage()
    p.setDefaultTimeout(3500)
    await ctx.route('**/*',route=>route.fulfill({contentType:'text/html',body:'<!doctype html><body></body>'}),{times:1})
    await p.goto('https://courses.invalid/')
    await p.evaluate(({items,fault})=>{
      document.body.innerHTML='<span>选择收藏课程</span><span>收藏学年学期：2026-2027学年第二学期第1批次</span><div class="jxrwlist"></div><div class="el-dialog__wrapper" hidden><span class="el-dialog__title"></span><button type="button" aria-label="Close" class="el-dialog__headerbtn">关闭</button></div>'
      const box=document.querySelector('.el-dialog__wrapper')
      box.querySelector('button').onclick=()=>box.hidden=true
      const table=name=>{
        const div=document.createElement('div')
        div.className=name
        div.innerHTML='<table class="el-table__body"><tbody></tbody></table>'
        document.querySelector('.jxrwlist').append(div)
        return div.querySelector('tbody')
      }
      const left=table('el-table__fixed'),main=table('el-table__body-wrapper'),right=table('el-table__fixed-right')
      const row=(t,a)=>{
        const tr=t.insertRow()
        for(let i=0;i<14;i++)tr.insertCell().textContent=a[i]??''
        return tr
      }
      items.forEach(({kcdm,kcmc,jxjhid,zxf},i)=>{
        const title=row(left,[i+1,'['+kcdm+']'+kcmc]).cells[1]
        if(i%2)title.insertAdjacentHTML('beforeend','<span hidden>tooltip</span>')
        row(main,['','','北京',zxf,'','','','','','',i<9?kcdm+'-1':''])
        const b=document.createElement('button')
        b.type='button';b.className='el-button el-button--text el-button--mini'
        b.textContent=fault==='button'&&i===1?'提交':fault==='mixed'&&i<9?'变更':fault==='none'?'确认选择':i%2?'选 择':'选择'
        const action=row(right,[]).cells[13]
        if(i%3===0)b.className='el-button'
        if(i%4===0)action.insertAdjacentHTML('beforeend','<button type="button" onclick="throw Error()">取消收藏</button>')
        action.append(b)
        b.onclick=async()=>{
          const url=fault==='write'&&i===1?'/unexpected':'/www/zy/xsxk/xk_xklist_xq'
          try{
            const params=new URLSearchParams({jxjhid})
            const result=await (i%2?fetch(url,{method:'POST',body:params}):fetch(url+'?'+params))
            const content=await result.json()
            box.querySelector('.el-table__body-wrapper')?.remove()
            const t=table('el-table__body-wrapper')
            box.append(t.parentNode.parentNode)
            const normal=()=>{for(const r of content.data.kclist)row(t,['',r.kcdm,r.kcmc,r.skbh])}
            if(fault==='dialog_loading'||fault==='dialog_delayed'){
              const loader=document.createElement('div');loader.className='el-loading-mask';loader.textContent='test loader';box.append(loader)
              if(fault==='dialog_delayed')setTimeout(()=>{loader.remove();normal()},350)
            }else if(fault==='dialog_placeholder')row(t,['placeholder'])
            else if(fault==='dialog_disjoint')row(t,['',kcdm,kcmc,'synthetic-extra'])
            else if(fault==='dialog_unstable'){
              const volatile=row(t,['',kcdm,kcmc,'not-listed'])
              const changing=setInterval(()=>{volatile.cells[3].textContent+='x'},25)
              setTimeout(()=>clearInterval(changing),3100)
            }else if(fault==='dialog_subset'){
              const r=content.data.kclist[0];row(t,['',r.kcdm,r.kcmc,r.skbh])
            }else if(fault==='dialog_extra'){
              normal();row(t,['',kcdm,kcmc,'synthetic-extra'])
            }else if(fault==='dialog_table_unrecognized')t.closest('.el-table__body-wrapper').remove()
            else if(fault!=='dialog_empty')normal()
            if(fault==='pagination'&&i===1)box.insertAdjacentHTML('beforeend','<div class="el-pagination">2</div>')
            box.querySelector('span').textContent=kcmc
            box.hidden=false
          }catch{}
        }
      })
    },{items:items.map(({course:{kcdm,kcmc,jxjhid,zxf}})=>({kcdm,kcmc,jxjhid,zxf})),fault})
    const data=await catalog(p)
    const {summary}=require('./browser.cjs')
    if(!fault && items[0].course.kcdm==='TEST1'){
      const before=summary(data,'catalog_only').result
      assert.equal(before.listed,9)
      assert.equal(before.details,0)
      assert.equal(before.status,'catalog_only')
      assert.equal(summary(data).result.status,'partial')
    }
    const byId=new Map(items.map(x=>[x.course.jxjhid,x.payload]))
    const fixture=async(route,id)=>{
      calls++
      const payload=fault==='stale'&&calls===2?items[0].payload:byId.get(id)
      return route.fulfill({status:fault==='busy'&&calls===2?429:200,json:payload})
    }
    try{
      const reason=await batch(p.mainFrame(),data,()=>true,n=>{done=n;if(n%25===0)progress(n)},{fixture})
      if(fault?.startsWith('dialog_')){
        assert.equal(calls,1)
        const r=summary(data,undefined,reason).result
        const diagnostic=fault.slice(7)
        if(diagnostic==='delayed'){
          assert.equal(r.status,'full');assert.equal(r.detail_diagnostics,undefined)
        }else{
          assert.equal(r.status,'partial');assert.equal(r.skipped.incomplete_dialog,1)
          assert.deepEqual(r.detail_diagnostics,{[diagnostic]:1});assert.equal(r.details,0)
          assert.equal(Boolean(data.courses[0].details_partial),['subset','extra'].includes(diagnostic))
        }
        return
      }
      if(['button','mixed','none'].includes(fault)){
        const skipped=fault==='button'?1:fault==='mixed'?9:items.length
        assert.equal(reason,'unrecognized_button')
        assert.equal(calls,items.length-skipped)
        const r=summary(data,'partial',reason).result
        assert.equal(r.details,calls)
        assert.equal(r.skipped.unrecognized_button,skipped)
        for(let j=0;j<items.length;j++)assert.equal(Object.keys(data.courses[j].classes).length===0,fault==='button'?j===1:j<skipped)
        return
      }
    }catch(e){
      if(!fault || ['button','mixed','none'].includes(fault))throw e
      assert.equal(done,1)
      assert.equal(calls,fault==='write'?1:2)
      assert.equal(e.message,({write:'detail_request_failed',stale:'wrong_course',busy:'detail_request_failed',pagination:'paginated'})[fault])
      return
    }
    assert(!fault)
    assert.equal(done,items.length)
    assert.equal(calls,items.length)
    let classes=0,meetings=0
    for(const [i,c] of data.courses.entries()){
      const rows=items[i].payload.data.kclist
      const ids=new Set(rows.map(r=>r.pkid))
      assert.equal(Object.keys(c.classes).length,ids.size)
      classes+=ids.size
      const observed=Object.values(c.classes).flatMap(g=>g.meetings.map(m=>[g.code,m.teacher,m.time]))
      const distinct=[...new Set(rows.map(r=>JSON.stringify([r.skbjdm,r.jsxm||'',r.cdmc||r.jczw||'',r.skfsmc||'',r.zcxl||'',r.zj??null,r.jcxl||'',r.jczw||''])))]
      assert.deepEqual(observed.sort(),distinct.map(r=>JSON.parse(r).slice(0,3)).sort())
      for(const r of rows){
        const size=items[i].payload.data.kxrs_dict?.[r.pkid]
        assert.equal(c.classes[r.skbjdm].limit,size?.xkrssx??null)
        assert.equal(c.classes[r.skbjdm].remaining_raw,size?.xxrs??null)
      }
      meetings+=observed.length
    }
    assert.equal(summary(data).result.status,'full')
    return {courses:done,classes,meetings,missing:0}
  }finally{await ctx.close()}
}
module.exports=async(browser,dir,stage)=>{
  const sample=generated()
  for(const fault of ['stale','write','busy','button','pagination']){
    stage('test_'+fault)
    await simulate(browser,sample.slice(0,3),fault,()=>{})
  }
  for(const diagnostic of ['loading','empty','table_unrecognized','placeholder','unstable','disjoint','subset','extra','delayed']){
    stage('dialog_'+diagnostic)
    await simulate(browser,sample.slice(3,4),'dialog_'+diagnostic,()=>{})
  }
  await simulate(browser,sample.slice(0,12),'mixed',()=>{})
  await simulate(browser,sample.slice(0,3),'none',()=>{})
  stage('batch_replay')
  const result=await simulate(browser,dir?history(dir):sample,null,n=>stage('checked_'+n))
  stage('batch_verified')
  return result
}
