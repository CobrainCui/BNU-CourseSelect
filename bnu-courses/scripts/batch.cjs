'use strict'
const {setTimeout: sleep}=require('node:timers/promises')
const endpoint='/www/zy/xsxk/xk_xklist_xq'
const permitted=new Set(['pcid','xn','xqm','zfx','xkjd','jxjhid','_'])
const skipOrder=['unrecognized_button','action_not_button','unsafe_action','ambiguous_action','no_button','inactive']
function ensure(ok,code){if(!ok)throw new RangeError(code)}
function readPlan(req,frame){
  try {
    const url=new URL(req.url()), page=new URL(frame.url())
    if(url.username||url.password||url.hash)return
    const prefix=page.pathname.split('/www/')[0]
    const pathOk=url.pathname===endpoint ||
      (url.host==='onevpn.bnu.edu.cn' && page.pathname.includes('/www/') &&
       url.pathname===prefix+endpoint)
    if(req.frame()!==frame || url.origin!==page.origin || !pathOk ||
       !['xhr','fetch'].includes(req.resourceType()) || !['GET','POST'].includes(req.method()))return
    const query=url.searchParams
    if(req.method()==='POST'){
      if(!/^application\/x-www-form-urlencoded\b/i.test(req.headers()['content-type']||''))return
      for(const [k,v] of new URLSearchParams(req.postData()||'')) query.append(k,v)
    }
    for(const [k,v] of query)if(!permitted.has(k)||query.getAll(k).length!==1||!/^[\w.-]{0,120}$/.test(v))return
    const id=query.get('jxjhid')
    if(/^[\w-]{1,100}$/.test(id||''))return id
  }catch{}
}
function decode(payload,course,plan){
  ensure(String(payload?.success)==='1' && String(payload.error)==='0' &&
    String(payload.code)==='200','unexpected_status')
  const rows=payload.data?.kclist
  ensure(Array.isArray(rows)&&rows.length,'empty_detail')
  const groups={},ids=new Set()
  for(const r of rows){
    ensure(r.jxjhid===plan && r.kcdm===course.code && r.kcmc?.trim().replace(/\s+/g,' ')===course.name,'wrong_course')
    ensure(r.pkid && r.skbh && r.skbjdm===course.code+'-'+r.skbh,'invalid_class')
    const extra=payload.data.kxrs_dict?.[r.pkid]||{}
    let group=groups[r.skbjdm]
    if(!group){
      ensure(!ids.has(r.pkid),'duplicate_identity')
      ids.add(r.pkid)
      group=groups[r.skbjdm]={code:r.skbjdm,label:r.skbjmc||'',limit:extra.xkrssx??null,
        enrolled_raw:extra.yxrs??null,remaining_raw:extra.xxrs??null,meetings:[],id:r.pkid}
    }
    ensure(group.id===r.pkid && group.label===(r.skbjmc||''),'mixed_class')
    const m={time:r.cdmc||r.jczw||'',teacher:r.jsxm||'',form:r.skfsmc||'',week_period_text:r.jczw||'',
      weeks:r.zcxl||'',weekday:r.zj??null,periods:r.jcxl||''}
    if(!group.meetings.some(x=>JSON.stringify(x)===JSON.stringify(m))) group.meetings.push(m)
  }
  for(const g of Object.values(groups))delete g.id
  return groups
}
async function activate(frame,i,course,term){
  const ok=await frame.locator('.jxrwlist').evaluate((g,{i,code,name,term})=>{
    const at=selector=>g.querySelector(':scope > '+selector+' table.el-table__body')?.rows[i]
    const left=at('.el-table__fixed'),right=at('.el-table__fixed-right'),main=at('.el-table__body-wrapper')
    // Compare the rendered cells exactly as catalog() does, ignoring hidden tooltip text.
    const rendered=c=>c?.innerText.trim().replace(/\s+/g,' ')
    if(!left || rendered(left.cells[0])!==String(i+1))return 'row_index_changed'
    if(rendered(left.cells[1])?.replace(/^\[([^\]]+)\]\s*/,'[$1]')!=='['+code+']'+name)return 'row_course_changed'
    const label=document.evaluate("//text()[contains(.,'收藏学年学期') and not(parent::script or parent::style)]",document,null,XPathResult.FIRST_ORDERED_NODE_TYPE,null).singleNodeValue
    if(!label?.textContent.includes(term))return 'term_changed'
    if(main && (main.cells.length!==14 || (rendered(main.cells[1]) && rendered(main.cells[1])!==rendered(left.cells[1]))))return 'main_row_changed'
    const row=right||main
    if(!row || row.cells.length!==14)return 'action_column_changed'
    const cell=row.cells[13]
    const buttons=[...cell.querySelectorAll('button')].filter(b=>b.getClientRects().length && getComputedStyle(b).visibility==='visible')
    const labels=['选择','查看教学班','教学班详情']
    // Element may insert spacing between two Chinese characters. Do not use substring matches.
    const buttonName=b=>rendered(b).replace(/[\s\u200b]+/gu,'')
    const choices=buttons.filter(b=>labels.includes(buttonName(b)))
    if(!choices.length){
      if(buttons.length && buttons.every(b=>b.disabled||['退选','取消收藏','已收藏','已选'].includes(buttonName(b))))return 'inactive'
      if(!buttons.length && !cell.querySelector('button,a,[role=button]') && !rendered(cell))return 'no_button'
      return buttons.length?'unrecognized_button':'action_not_button'
    }
    if(choices.length!==1)return 'ambiguous_action'
    const b=choices[0]
    if(b.disabled || b.classList.contains('is-disabled') || b.getAttribute('aria-disabled')==='true')return 'inactive'
    if(b.type!=='button'|| b.form || b.closest('a') || b.hasAttribute('formaction'))return 'unsafe_action'
    b.click()
    return true
  },{i,code:course.code,name:course.name,term})
  // Only skip known row-local mismatches before a click. Identity or page changes stop the batch.
  ensure(ok===true || skipOrder.includes(ok),typeof ok==='string'?ok:'entry_changed')
  return ok
}
async function batch(frame,data,validate,checkpoint,options={}){
  const ctx=frame.page().context()
  const completed=new Set()
  let slot=null,blocked=false
  // Only a single UI-initiated detail read may leave this isolated context at a time.
  const handler=async route=>{
    const req=route.request()
    const plan=readPlan(req,frame)
    if(blocked || !slot || slot.req || !plan || completed.has(plan) || !validate()){
      blocked=true
      slot?.resolve(null)
      return route.abort()
    }
    const active=slot
    active.req=req
    active.plan=plan
    try{
      if(options.fixture)await options.fixture(route,plan)
      else {
        const result=await route.fetch({maxRedirects:0,maxRetries:0,timeout:15000})
        try{
          if(result.status()!==200){
            active.resolve(null)
            await route.abort()
            return
          }
          await route.fulfill({response:result})
        }finally{await result.dispose()}
      }
      active.resolve(await req.response())
    }catch{active.resolve(null);await route.abort().catch(()=>{})}
  }
  await ctx.route('**/*',handler)
  const modal=frame.locator('.el-dialog__wrapper:visible')
  const timeout=options.fixture?3000:18000
  const count=Math.min(data.courses.length,options.limit??data.courses.length)
  let cooldown=false
  data.skipped={}
  for(let i=0;i<count;i++){
    const course=data.courses[i]
    if(cooldown && !options.fixture)await sleep(3000)
    cooldown=false
    ensure(!blocked && validate() && !await modal.count(),'page_changed')
    let timer
    const response=new Promise(resolve=>{slot={resolve}})
    try{
      const action=await activate(frame,i,course,data.term)
      if(action!==true){
        ensure(!blocked && !slot.req && validate(),'unexpected_request')
        data.skipped[action]=(data.skipped[action]||0)+1
        continue
      }
      cooldown=true
      const res=await Promise.race([response,new Promise(resolve=>{timer=setTimeout(()=>resolve(null),timeout)})])
      ensure(!blocked && res?.status()===200,'detail_request_failed')
      const payload=await Promise.race([res.json(),new Promise((_,reject)=>{
        clearTimeout(timer)
        timer=setTimeout(()=>reject(new RangeError('body_timeout')),timeout)
      })])
      const groups=decode(payload,course,slot.plan)
      completed.add(slot.plan)
      slot=null
      await modal.locator('.el-dialog__title').waitFor({timeout})
      ensure((await modal.locator('.el-dialog__title').textContent()).trim().replace(/\s+/g,' ')===course.name,'wrong_dialog')
      const rows=modal.locator('.el-table__body-wrapper table.el-table__body tbody tr')
      await rows.first().waitFor({state:'attached',timeout})
      await modal.locator('.el-loading-mask:visible').first().waitFor({state:'hidden',timeout})
      ensure(!await modal.locator('.el-pagination:visible').count(),'paginated')
      const displayed=await rows.evaluateAll(list=>list.map(r=>[r.cells[1]?.textContent.trim(),r.cells[3]?.textContent.trim()]))
      const keys=new Set(displayed.map(([code,n])=>code+'-'+n))
      ensure(keys.size===Object.keys(groups).length && Object.keys(groups).every(k=>keys.has(k)),'incomplete_dialog')
      const dismiss=modal.locator('button.el-dialog__headerbtn[aria-label="Close"]')
      ensure(!blocked && validate() && await dismiss.count()===1,'close_changed')
      ensure(await dismiss.evaluate(b=>{if(b.form || b.closest('a'))return false;b.click();return true}),'close_changed')
      await modal.waitFor({state:'hidden',timeout})
      ensure(!blocked && validate(),'unexpected_request')
      course.classes=groups
      checkpoint(i+1)
    }finally{clearTimeout(timer);slot=null}
  }
  ensure(!blocked && validate(),'unexpected_request')
  if(Object.keys(data.skipped).length) return Object.keys(data.skipped).sort((a,b)=>data.skipped[b]-data.skipped[a] || skipOrder.indexOf(a)-skipOrder.indexOf(b))[0]
  // Deliberately leave the deny-by-default route active until the temporary context closes.
}
module.exports={batch,decode,readPlan,skipOrder}
