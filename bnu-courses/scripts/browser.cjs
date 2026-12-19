'use strict'
const fs = require('node:fs')
const path = require('node:path')
const {randomUUID} = require('node:crypto')
const {setTimeout: sleep} = require('node:timers/promises')
const grid = '.jxrwlist'
const dialog = '.el-dialog__wrapper:visible'
function check(ok, msg) { if (!ok) throw new RangeError(msg) }
function trusted(url) {
  try {
    const u=new URL(url)
    return u.protocol==='https:' && ['ss.bnu.edu.cn','onevpn.bnu.edu.cn'].includes(u.host)
  } catch {return false}
}
async function catalog(frame) {
  check(await frame.getByText('选择收藏课程',{exact:true}).count() === 1, '请选择收藏课程列表')
  const data = await frame.locator(grid).evaluate(g => {
    const rows = (selector,keys) => Array.from(g.querySelector(selector)?.rows??[], r =>
      Array.from(r.cells, (c,i) => keys.includes(i)?c.innerText.trim().replace(/\s+/g,' '):''))
    const label=document.evaluate("//text()[contains(.,'收藏学年学期') and not(parent::script or parent::style)]",document,null,XPathResult.FIRST_ORDERED_NODE_TYPE,null).singleNodeValue
    const term=label?.textContent.match(/收藏学年学期[：:]\s*([0-9年学期第批次一二三四五六七八九十春夏秋冬短小学期\- ]+)/)?.[1]?.trim()
    return {term,left:rows(':scope > .el-table__fixed table.el-table__body',[0,1]),
      main:rows(':scope > .el-table__body-wrapper table.el-table__body',[1,3,5,10])}
  })
  check(!await frame.locator('.el-pagination:visible,.el-loading-mask:visible').count(),'分页或正在加载')
  const {term,left,main}=data
  check(term?.includes('学期') && left.length && left.length===main.length,'学期或行数校验失败')
  const seen = new Set()
  const courses = left.map((l,i)=>{
    const r=main[i]
    const m=l[1]?.match(/^\[([A-Za-z0-9_-]+)\](.+)$/)
    check(m && l.length===14 && r.length===14 && l[0]===String(i+1) && /^\d+(\.\d+)?$/.test(r[3]) &&
      (!r[1] || r[1]===l[1]) && !seen.has(m[1]),'课程错位、重复或列变化')
    seen.add(m[1])
    return {code:m[1],name:m[2].trim(),credit:Number(r[3]),category:r[5],
      has_listed_class:Boolean(r[10] && !['-','--','无'].includes(r[10])),classes:{}}
  })
  return {term,courses}
}
async function details(box,course) {
  const title=await box.locator('.el-dialog__title').textContent()
  check(title.trim()===course.name,'弹窗名称错配')
  check(!await box.locator('.el-pagination:visible,.el-loading-mask:visible').count(),'详情分页或加载中')
  const rows=await box.locator('.el-table__body-wrapper table.el-table__body').evaluate(t=>
    Array.from(t.rows,r=>Array.from(r.cells,c=>c.textContent.trim().replace(/\s+/g,' '))))
  check(rows.length,'无班级记录')
  const groups={}
  for (const r of rows) {
    check(r.length===18 && r[1]===course.code && r[2]===course.name && r[3],'课程或班号不匹配')
    const code=r[1]+'-'+r[3]
    const group=groups[code]??={code,label:r[4],limit:r[5],enrolled_raw:r[6],remaining_raw:r[7],meetings:[]}
    check(group.label===r[4] && group.limit===r[5],'班级数据冲突')
    const meeting={time:r[14]||r[13],teacher:r[11],form:r[12],week_period_text:r[13]}
    if (!group.meetings.some(m=>JSON.stringify(m)===JSON.stringify(meeting))) group.meetings.push(meeting)
  }
  return groups
}
const messages={"FULL": "获取完成：共读取 {courses} 门课程、{classes} 个教学班信息。", "PART": "部分获取完成：共 {courses} 门目录（其中 {listed} 门列表显示候选班号），{details} 门已核实完整详情，{missing} 门暂缺详情。", "CAT": "仅读取 {courses} 门课程目录（其中 {listed} 门列表显示候选班号），本次未查询教学班详情。"}
function summary(data,state,reason){
  const partial=data.courses.filter(c=>c.details_partial===true).length
  const missing=data.courses.filter(c=>c.details_partial===true || !Object.keys(c.classes).length).map(c=>c.code)
  const classes=data.courses.flatMap(c=>Object.values(c.classes))
  const meetings=classes.flatMap(c=>c.meetings)
  const counts={courses:data.courses.length,classes:classes.length,meetings:meetings.length,
    multiple:classes.filter(c=>c.meetings.length>1).length,
    unscheduled:meetings.filter(m=>!m.time || m.time.includes('不排时间')).length,missing:missing.length}
  const listed=data.courses.filter(c=>c.has_listed_class===true || c.listed?.class_code && !['-','--','无'].includes(c.listed.class_code)).length
  const status=state || (missing.length?'partial':'full')
  const values={...counts,listed,details:counts.courses-missing.length}
  if(partial)values.partial_details=partial
  const routeDiagnostic=require('./batch.cjs').safeRouteDiagnostic(data.route_diagnostic)
  if(routeDiagnostic)values.route_diagnostic=routeDiagnostic
  if(Number.isSafeInteger(data.route_filtered) && data.route_filtered>0 && data.route_filtered<=2*counts.courses)
    values.route_filtered=data.route_filtered
  if(data.diagnostic_sample)values.diagnostic_sample={...data.diagnostic_sample}
  if(data.nav_diagnostics?.length)values.nav_diagnostics=[...data.nav_diagnostics]
  if(data.detail_diagnostics){
    const anomalies={}
    for(const key of ['loading','empty','table_unrecognized','placeholder','unstable','disjoint','subset','extra']){
      const n=data.detail_diagnostics[key]
      if(Number.isSafeInteger(n) && n>0 && n<=counts.courses)anomalies[key]=n
    }
    if(Object.keys(anomalies).length)values.detail_diagnostics=anomalies
  }
  if(data.continuation_evidence && data.diagnostic_sample){
    const evidence={}
    const perSlot=['observations','unknown','truncated']
    const perRow=['eligible_rows','co_blank','course_blank_only','class_blank_only','adjacent_to_anchor','after_anchor',
      'name_empty','name_exact','name_conflict','visible_fields_complete','no_match','ambiguous_match','unique_decoded_match',
      'match_other_class','duplicate_rendered','anchored_unique_nonrepeat']
    for(const k of [...perSlot,...perRow]){
      const n=data.continuation_evidence[k]
      if(Number.isSafeInteger(n) && n>=0 && n<=Math.min(12,counts.courses)*(perSlot.includes(k)?1:512))evidence[k]=n
    }
    if(evidence.observations>0)values.continuation_evidence=evidence
  }
  if(data.placeholder_shape){
    const shape={}
    const perSlot=['observations','unknown','truncated']
    const perRow=['tables','rows','short','nominal','other_width','spanning','hidden','nested','missing_course_cell','blank_course_cell','missing_class_cell','blank_class_cell']
    for(const key of [...perSlot,...perRow]){
      const n=data.placeholder_shape[key]
      const max=counts.courses*(perSlot.includes(key)?1:512)
      if(Number.isSafeInteger(n) && n>=0 && n<=max)shape[key]=n
    }
    if(shape.observations>0)values.placeholder_shape=shape
  }
  if(data.skipped){
    const skipped={}
    for(const key of ['inactive','no_button','unrecognized_button','action_not_button','ambiguous_action','unsafe_action','incomplete_dialog']){
      const n=data.skipped[key]
      if(Number.isSafeInteger(n) && n>0 && n<=counts.courses)skipped[key]=n
    }
    if(Object.keys(skipped).length)values.skipped=skipped
  }
  let message=messages[status==='full'?'FULL':status==='catalog_only'?'CAT':'PART'].replace(/\{(\w+)\}/g,(_,k)=>values[k])
  if(status==='partial' && values.details===0 && !partial){
    if(reason==='detail_request_failed' && values.route_filtered){
      message='已读到 '+counts.courses+' 门目录。页面发出了额外请求，已拦截；未收到可核实的教学班详情。'
    }else if(reason==='unexpected_request' || routeDiagnostic){
      message='已读到 '+counts.courses+' 门目录；读取详情时出现非预期请求，已停止，没有可排课的教学班详情。'
    }else if(reason==='incomplete_dialog'){
      message='已读到 '+counts.courses+' 门课程目录，但返回的教学班与页面显示不一致，没有可核实的详情，暂无法排课。'
    }else if(reason || values.skipped){
      message='已读到 {courses} 门目录，但未识别教学班入口、详情为零，窗口已自动关闭，暂无法排课，不用手动逐门点或重新登录。'.replace('{courses}',counts.courses)
      if(reason!=='unrecognized_button' && !values.skipped?.unrecognized_button)message=message.replace('但未识别教学班入口、','')
    }else{
      message='已读到 {courses} 门目录，详情为零，暂无法排课。'.replace('{courses}',counts.courses)
    }
  }
  if(status==='partial' && partial)message+=' 其中 '+partial+' 门只保留了能同时核实的部分教学班，不能据此排完整课表。'
  if(status==='partial' && !partial && values.details>0 && values.skipped?.incomplete_dialog)message+=' 有课程的教学班和页面显示未能对上，已跳过。'
  if(status==='partial' && (values.details>0 || partial) && (reason==='unexpected_request' || routeDiagnostic))
    message+=' 读取过程中出现非预期请求，已停止并保留已核实部分。'
  const sample=values.diagnostic_sample
  if(status==='partial' && sample && [sample.attempted,sample.complete,sample.misses].every(Number.isSafeInteger) &&
      sample.attempted>=0 && sample.attempted<=12 && sample.attempted<=counts.courses &&
      sample.complete>=0 && sample.misses>=0 && sample.complete+sample.misses<=sample.attempted){
    message='小样本诊断结束：目录共 '+counts.courses+' 门，本轮尝试 '+sample.attempted+' 门，'+sample.complete+' 门详情读全，'+
      sample.misses+' 门未读全。其余 '+(counts.courses-sample.attempted)+' 门未测试。'
    const interrupted=sample.attempted-sample.complete-sample.misses
    if(interrupted)message+=' 另有 '+interrupted+' 门已尝试但未判定。'
    if(reason==='unexpected_request' || routeDiagnostic)message+=' 遇到非预期请求已停止。'
    message+=' 本轮只保存汇总，不用于排课。'
  }
  const safeHint={unexpected_field:"请求带有尚未核实的字段，已停止读取详情。",duplicate_field:"请求有重复字段，已停止读取详情。",invalid_value_shape:"请求字段格式与预期不符，已停止读取详情。"}[routeDiagnostic?.parameter_shape]
  if(status==="partial" && safeHint){
    const detailHint=safeHint+" "+"未收藏或提交，教务登录窗口将关闭。"
    message=sample?message+" "+detailHint:"已读取 "+counts.courses+" 门课程目录；"+detailHint
  }
  if(status==="partial" && sample && Number.isSafeInteger(sample.attempted) && sample.attempted>=0 && sample.attempted<counts.courses)message+=" "+"未测试的课程不计失败，也不用于排课。"
  return {counts,missing,result:{status,...values,reason,message:status==="running"?null:message}}
}
function atomic(out,name,value){
  const temp=path.join(out,randomUUID())
  fs.writeFileSync(temp,JSON.stringify(value),{mode:0o600,flag:'wx'})
  fs.renameSync(temp,path.join(out,name))
}
function save(out,source,data,state,reason) {
  const {counts,missing,result}=summary(data,state,reason)
  if(typeof out==='function') out({...data,counts,missing,result})
  else {
    if(!Array.isArray(data.nav_diagnostics))atomic(out,'courses.json',{...data,source,counts,missing,result,scope:'当前列表，可能受筛选限制',saved_at:new Date().toISOString()})
    atomic(out,'status.json',result)
  }
  process.exitCode=0
  if(result.status!=='running')console.log(JSON.stringify(result))
  return result
}
async function offline(ctx,file,out) {
  await ctx.setOffline(true)
  await ctx.route('**/*', r=>r.abort())
  const p=await ctx.newPage()
  const fragment=fs.readFileSync(file,'utf8').match(/<!--StartFragment-->([\s\S]*?)<!--EndFragment-->/)
  check(fragment,'需要课程页 HTML 片段')
  await p.setContent(fragment[1],{waitUntil:'domcontentloaded'})
  const data=await catalog(p)
  const box=p.locator(dialog)
  if (await box.count()===1) {
    const code=(await box.locator('.el-table__body-wrapper tbody tr').first().locator('td').nth(1).textContent()).trim()
    const course=data.courses.find(c=>c.code===code)
    check(course,'弹窗课程不在列表中')
    course.classes=await details(box,course)
  }
  const hasDetails=data.courses.some(c=>Object.keys(c.classes).length)
  save(out,'saved-html',data,hasDetails?undefined:'catalog_only')
}
async function observe(frame,data,initial,validate) {
  const box=frame.locator(dialog)
  if(await box.count()!==1 || await box.locator('.el-loading-mask:visible').count()) return false
  const rows=box.locator('.el-table__body-wrapper table.el-table__body tr')
  if(!await rows.count()) return false
  const code=(await rows.first().locator('td').nth(1).textContent()).trim()
  const course=data.courses.find(c=>c.code===code)
  check(course,'弹窗不属于当前目录')
  if(Object.keys(course.classes).length) return false
  check(validate() && initial===JSON.stringify(await catalog(frame)),'列表或页面状态变化')
  const groups=await details(box,course)
  await sleep(400)
  if(!validate() || !await box.count()) return false
  check(JSON.stringify(groups)===JSON.stringify(await details(box,course)),'弹窗数据正在变化')
  course.classes=groups
  return true
}
async function collect(frame,out,watch,validate,stage=()=>{},diag=false,nav=[]) {
  const data=await catalog(frame)
  const initial=JSON.stringify(data)
  await sleep(850)
  check(validate() && initial===JSON.stringify(await catalog(frame)),'列表仍在变化')
  if(diag)data.nav_diagnostics=nav
  stage('catalog_read')
  if(watch==='batch'||watch==='pilot'){
    const {batch}=require('./batch.cjs')
    save(out,'browser',data,'running')
    let reason
    try{
      reason=await batch(frame,data,validate,()=>{
        save(out,'browser',data,'running')
        stage('detail_read')
      },{limit:watch==='pilot'?3:data.courses.length,diagnostic:diag})
    }catch(e){
      if(e.code && /^E[A-Z]+$/.test(e.code))throw e
      reason=frame.page().isClosed()?'closed':e.name==='TimeoutError'?'timeout':
        e instanceof RangeError && /^[a-z_]+$/.test(e.message)?e.message:'detail_stopped'
    }
    return save(out,'browser',data,diag||reason?'partial':undefined,reason||(diag?'diagnostic_sample':undefined))
  }
  if(!watch)return save(out,'browser',data,'catalog_only')
  save(out,'browser',data,'running')
  stage('waiting_for_details')
  console.log('只记录本人打开的教学班详情。请停留两秒，关闭窗口结束。')
  const end=Date.now()+600000
  while(Date.now()<end && !frame.page().isClosed() && data.courses.some(c=>!Object.keys(c.classes).length)) {
    await sleep(650)
    if(frame.page().isClosed()) break
    check(validate(),'已离开教务页')
    try {
      if(await observe(frame,data,initial,validate)) {
        save(out,'browser',data)
        stage('detail_read')
      }
    } catch(e) {
      if(frame.page().isClosed()) break
      throw e
    }
  }
}
async function consent(ctx,entry,summary) {
  const tab=await ctx.newPage()
  try {
    await tab.setContent(`<!doctype html><html lang="zh"><meta charset="utf-8"><meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'">
    <title>北师大选课 · 单次授权</title><style>body{font:17px/1.8 system-ui;color:#152e43;background:#f1f6fa}main{background:white;max-width:600px;margin:6vh auto;padding:40px;border-radius:18px}h1{font-size:26px}button{font:inherit;border:0;color:#143047;padding:10px 20px;border-radius:8px;cursor:pointer}#yes{background:#07598a;color:white;margin-left:18px}</style>
    <main>北师大选课助手 · ${entry==='vpn'?'OneVPN':entry==='direct'?'直连':'优先直连，网络不通时改用 OneVPN'}<h1>本次只读获取课程与教学班信息授权</h1>
    <p>仅在你本人登录后，本次只读当前页课程信息并自动逐门查询班号、教师、上课时间地点和剩余名额，数据仅存本机排课。</p>
    <p>本人登录后，仅对可明确识别的课程菜单自动导航，不做选课、收藏或提交操作。</p>
    <p>学期、课名、课号、学分、类别 · 班号、教师、时间地点、名额</p>
    <p>${summary?'自测结果只以统计摘要保存在本地。':'关窗即可停止后续读取。'}</p>
    <button id="no" autofocus>暂不授权</button> <button id="catalog">仅读当前课程目录</button><button id="yes">同意，自动读取教学班详情</button></main></html>`)
    check(tab.url()==='about:blank','consent_required')
    const decision=await Promise.race([
      tab.evaluate(()=>new Promise(resolve=>{
        document.addEventListener('click',event=>{
          if(event.isTrusted && event.target.matches('button'))resolve(event.target.id)
        })
        setTimeout(()=>resolve(false),300000)
      })),
      tab.waitForEvent('close',{timeout:0}).then(()=>false)
    ])
    check(['catalog','yes'].includes(decision) && tab.url()==='about:blank','consent_required')
    return decision==='yes'?'batch':false
  } finally {await tab.close().catch(()=>{})}
}
async function openEntry(p,entry,stage) {
  check(entry==='direct','direct_only')
  return p.goto('https://ss.bnu.edu.cn/',{waitUntil:'commit',timeout:45000})
}
// Batch entry is not a general navigation label. Accept only the documented read-only catalogue route.
const batchEntryKey='read_only_batch_catalog_entry'
async function navigateBatch(frames,clicked,note) {
  if(clicked.has(batchEntryKey))return false
  const matches=[]
  let rejected=false
  for(const f of frames){
    if(f.isDetached() || !trusted(f.page().url()) || !trusted(f.url()))continue
    const frameUrl=f.url()
    const candidate=await f.evaluate(()=>{
      const norm=t=>String(t??'').trim().replace(/\s+/g,' ')
      const visible=e=>Boolean(e.getClientRects().length && !e.closest('[hidden],[inert],[aria-hidden="true"]') &&
        !['hidden','collapse'].includes(getComputedStyle(e).visibility))
      const pageTitles=[...document.querySelectorAll('h1,h2,h3,[role="heading"],[aria-current="page"]')]
        .filter(e=>visible(e) && norm(e.textContent)==='网上选课')
      if(!pageTitles.length)return null
      const term=/^([0-9]{4})[-－–]([0-9]{4})\s*学年\s*第([一二12])\s*学期\s*第(?:[1-9][0-9]?|[一二三四五六七八九十]{1,3})\s*批次$/
      const terms=[...document.querySelectorAll('main *,[role="main"] *')]
        .filter(e=>e.children.length===0 && visible(e) && term.test(norm(e.textContent)))
      if(!terms.length)return null
      if(terms.length!==1)return {rejected:true}
      const m=norm(terms[0].textContent).match(term)
      if(+m[2]!==+m[1]+1)return {rejected:true}
      const card=terms[0].closest('article,section,li,[role="group"],.el-card')
      if(!card || card===card.closest('main,[role="main"]'))return {rejected:true}
      const controls=[...card.querySelectorAll('a,button,[role="link"],[role="button"]')]
        .filter(e=>visible(e) && ['立即进入 →','立即进入→'].includes(norm(e.innerText)))
      if(controls.length!==1)return {rejected:true}
      const a=controls[0]
      if(a.tagName!=='A' || !a.hasAttribute('href') || a.closest('form,[aria-disabled="true"],[tabindex="-1"]') ||
         a.hasAttribute('download') || a.hasAttribute('formaction') || a.hasAttribute('onclick') ||
         a.hasAttribute('ping') || document.querySelector('base[target]') ||
         !['','_self',null].includes(a.getAttribute('target')))return {rejected:true}
      try {
        const u=new URL(a.href), current=new URL(location.href)
        if(u.origin!==current.origin || u.protocol!=='https:' || u.username || u.password || u.search ||
           u.pathname!=='/www/dd/vue/spa/pkk' || u.href===current.href)return {rejected:true}
        const h=u.hash.match(/^#\/kcsc\?(.+)$/)
        if(!h)return {rejected:true}
        const entries=[...new URLSearchParams(h[1])]
        const params=Object.fromEntries(entries)
        if(entries.length!==3 || Object.keys(params).length!==3 || !/^[A-Za-z0-9_-]{1,80}$/.test(params.pcid??'') ||
          ![m[1],m[2]].includes(params.xn) || params.xqm!==(['一','1'].includes(m[3])?'1':'2'))return {rejected:true}
        return {href:u.href}
      }catch{return {rejected:true}}
    })
    if(candidate?.rejected){rejected=true;continue}
    if(candidate?.href)matches.push([f,frameUrl,candidate.href])
  }
  if(rejected || matches.length!==1){
    if(rejected || matches.length>1)note('batch_entry_manual_required')
    return false
  }
  const [f,frameUrl,href]=matches[0]
  if(f.isDetached() || f.url()!==frameUrl || !trusted(f.page().url()))return false
  clicked.add(batchEntryKey)
  note('batch_entry_attempted')
  // Do not invoke application handlers on this optional transition; follow only the validated anchor destination.
  await f.goto(href,{waitUntil:'domcontentloaded',timeout:6000})
  note('batch_entry_returned')
  return true
}

// No screen control; only a uniquely identified, read-only navigation item.
async function navigateCatalog(frames,clicked,note=()=>{}){
  note(frames.length?'trusted_frames':'no_trusted_frames')
  for(const name of ['选择收藏课程','网上选课','课程服务']){
    if(clicked.has(name))continue
    const candidates=[]
    for(const f of frames){
      if(!trusted(f.page().url()) || !trusted(f.url()) || f.isDetached())continue
      const opts={name,exact:true}
      const found=f.getByRole('link',opts).or(f.getByRole('menuitem',opts)).or(f.getByRole('tab',opts))
      for(const item of await found.all())if(await item.isVisible())candidates.push([f,item])
    }
    if(!candidates.length)continue
    if(candidates.length!==1){note('ambiguous');return false}
    const [f,item]=candidates[0]
    if(!await item.isEnabled() || !trusted(f.page().url()) || !trusted(f.url()) || f.isDetached()){note('candidate_rejected');return false}
    const permitted=await item.evaluate(el=>{
      if(el.closest('form') || el.hasAttribute('formaction') ||
          el.getAttribute('aria-selected')==='true' || el.getAttribute('aria-expanded')==='true' ||
          el.getAttribute('aria-disabled')==='true' || (el.tagName==='BUTTON' && el.type!=='button'))return false
      const link=el.closest('a')
      if(!link)return true
      if(link.hasAttribute('download') || !['','_self',null].includes(link.getAttribute('target')))return false
      const href=link.getAttribute('href')
      if(!href || href==='#')return true
      const target=new URL(href,location.href)
      return target.origin===location.origin && target.protocol==='https:' && !target.username && !target.password
    })
    if(!permitted){note('candidate_rejected');return false}
    clicked.add(name)
    note('click_attempted')
    await item.click({timeout:1800})
    note('click_returned')
    return true
  }
  if(await navigateBatch(frames,clicked,note))return true
  note('zero_safe_candidates')
  return false
}
const batchManualHint='无法安全自动打开选课批次。若当前页显示本学期的批次卡片，请只点对应卡片里的「立即进入」，不要勾选、收藏或提交。课程列表出现后会继续只读采集。'
function catalogWaitOutcome(hasWindow,manualBatch){
  return hasWindow ? {
    reason:'catalog_wait_timeout',
    message:manualBatch ?
      '等待选课批次入口超时，本次未读取课程列表或教学班详情。若页面再次出现，请只进入对应批次，不要勾选、收藏或提交。' :
      '等待课程列表超时，本次未读取课程列表或教学班详情。'
  } : {
    reason:'catalog_window_closed',
    message:'课程列表出现前，教务窗口已关闭，本次没有继续读取，也不会自动重新登录。'
  }
}
async function live(ctx,out,watch,entry='auto',stage=()=>{},diag=false) {
  const nav=[]
  let manualBatch=false, navDirty=false
  const note=event=>{
    const newHint=event==='batch_entry_manual_required' && !manualBatch
    if(newHint)manualBatch=true
    const newDiagnostic=diag && !nav.includes(event)
    if(newDiagnostic)nav.push(event)
    if(newHint || newDiagnostic)navDirty=true
  }
  if(entry==='auto')entry='direct'
  check(!watch && entry==='direct','direct_only')
  stage('waiting_for_consent')
  const choice=await consent(ctx,entry,typeof out==='function')
  if(choice)await ctx.routeWebSocket('**/*',ws=>ws.close())
  const p=await ctx.newPage()
  stage('opening')
  const response=await openEntry(p,entry,stage)
  check(response && response.ok(),'入口响应异常')
  stage('waiting_for_catalog')

  const deadline=Date.now()+600000,clicked=new Set()
  while(Date.now()<deadline && ctx.pages().length) {
    await sleep(1000)
    if(Date.now()>=deadline || !ctx.pages().length)break
    let f
    try {
      const matches=[],frames=[]
      for(const page of ctx.pages().filter(p=>trusted(p.url()))) {
        for(const candidate of page.frames().filter(f=>trusted(f.url()))) {
          frames.push(candidate)
          if(await candidate.locator(grid+':visible').count()) matches.push(candidate)
        }
      }
      if(!matches.length){
        try {await navigateCatalog(frames,clicked,note)}
        finally {
          if(navDirty){
            navDirty=false
            stage('waiting_for_catalog',nav,manualBatch?batchManualHint:undefined)
          }
        }
        continue
      }
      if(matches.length!==1) continue
      f=matches[0]
      if(!await f.locator(grid+' .el-table__fixed tbody tr').count() ||
          await f.locator('.el-loading-mask:visible').count()) continue
    } catch(e) {
      if(e.name==='TimeoutError' || /detached|navigation|context was destroyed|has been closed/i.test(e.message)) continue
      throw e
    }
    stage('reading_catalog')
    const top=f.page().url(),url=f.url()
    return collect(f,out,choice,()=>trusted(top)&&trusted(url)&&f.page().url()===top&&f.url()===url&&!f.isDetached(),stage,diag,nav)
  }
  const stopped=catalogWaitOutcome(ctx.pages().length>0,manualBatch)
  const err=new RangeError(stopped.message)
  err.catalogWaitOutcome=stopped
  throw err
}
async function holdResult(browser,school,result,waitMs=120000){
  if(!school.pages().length)return
  // The visible receipt has no connection to the authenticated context.
  const local=await browser.newContext({offline:true,javaScriptEnabled:false})
  try {
    const tab=await local.newPage()
    await school.close()
    const text=String(result?.message||'本次没有可核实的教学班详情。').replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;')
    await tab.setContent(`<!doctype html><html lang="zh"><meta charset="utf-8"><meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'"><title>北师大选课 · 本次结果</title><main style="font:18px/1.8 system-ui;max-width:42em;margin:12vh auto"><h1>本次采集已结束</h1><p>${text}</p><p>教务登录窗口已关闭。此页只显示结果，可直接关闭，不需要重新登录。</p></main></html>`)
    await tab.waitForEvent('close',{timeout:waitMs}).catch(()=>{})
  } finally {await local.close()}
}
async function main([out,flag,file,...rest]) {
  check(flag!=='--vpn','本内测版仅支持直连，暂不支持 OneVPN')
  check(out && !out.startsWith('-') && !rest.length &&
    (flag==='--html'?file:!file && (!flag || flag==='--vpn' || flag==='--direct' || flag==='--diagnostic-sample')),'参数错误')
  const {chromium}=require('./vendor/playwright-core')
  fs.mkdirSync(out,{mode:0o700})
  let browser,ctx,phase,navDiagnostic=[]
  const stage=(name,nav,message)=>{
    if(nav)navDiagnostic=[...nav]
    if(file)return
    phase=name
    if(name==='detail_read')return
    atomic(out,'status.json',{status:'running',phase,...(message?{message}:{}),...(navDiagnostic.length?{nav_diagnostics:navDiagnostic}:{}),updated_at:new Date().toISOString()})
  }
  try {
    stage('starting')
    for(const channel of ['msedge','chrome']) {
      try {browser=await chromium.launch({channel,headless:Boolean(file)});break} catch {}
    }
    check(browser,'未能启动独立 Edge 或 Chrome')
    ctx=await browser.newContext({acceptDownloads:false,javaScriptEnabled:!file,serviceWorkers:'block'})
    ctx.setDefaultTimeout(6000)
    if(file) await offline(ctx,file,out)
    else {
      const result=await live(ctx,out,false,flag==='--vpn'?'vpn':flag==='--direct'?'direct':'auto',stage,flag==='--diagnostic-sample')
      if(result)await holdResult(browser,ctx,result).catch(()=>{})
    }
  }catch(e){
    if(!file){
      const catalogStop=phase==='waiting_for_catalog'?e.catalogWaitOutcome:undefined
      const reason=catalogStop?.reason||(phase==='waiting_for_consent'?'consent_not_completed':
        phase==='waiting_for_catalog'?'catalog_not_found':
        phase==='reading_catalog'?'catalog_validation_failed':
        ['catalog_read','detail_read'].includes(phase)?'collection_failed':'startup_failed')
      atomic(out,'status.json',{status:'stopped',phase,reason,...(catalogStop?{message:catalogStop.message}:{}),...(navDiagnostic.length?{nav_diagnostics:navDiagnostic}:{}),updated_at:new Date().toISOString()})
      if(catalogStop?.reason==='catalog_wait_timeout' && ctx?.pages().length)await holdResult(browser,ctx,catalogStop).catch(()=>{})
    }
    throw e
  } finally {await browser?.close()}
}
module.exports={trusted,catalog,details,collect,live,openEntry,summary,navigateCatalog,navigateBatch,holdResult,catalogWaitOutcome}
if(require.main===module) main(process.argv.slice(2)).catch(e=>{
  process.exitCode=1
  console.error(e instanceof RangeError?e.message:e.code==='EEXIST'?'请使用新的输出目录':
    e.code==='MODULE_NOT_FOUND'?'缺少 playwright-core':'页面或文件读取中断，请核对登录和页面结构')
})
