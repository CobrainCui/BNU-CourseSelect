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
  const missing=data.courses.filter(c=>!Object.keys(c.classes).length).map(c=>c.code)
  const classes=data.courses.flatMap(c=>Object.values(c.classes))
  const meetings=classes.flatMap(c=>c.meetings)
  const counts={courses:data.courses.length,classes:classes.length,meetings:meetings.length,
    multiple:classes.filter(c=>c.meetings.length>1).length,
    unscheduled:meetings.filter(m=>!m.time || m.time.includes('不排时间')).length,missing:missing.length}
  const listed=data.courses.filter(c=>c.has_listed_class===true || c.listed?.class_code && !['-','--','无'].includes(c.listed.class_code)).length
  const status=state || (missing.length?'partial':'full')
  const values={...counts,listed,details:counts.courses-missing.length}
  if(data.skipped){
    const skipped={}
    for(const key of ['inactive','no_button','unrecognized_button','action_not_button','ambiguous_action','unsafe_action']){
      const n=data.skipped[key]
      if(Number.isSafeInteger(n) && n>0 && n<=counts.courses)skipped[key]=n
    }
    if(Object.keys(skipped).length)values.skipped=skipped
  }
  let message=messages[status==='full'?'FULL':status==='catalog_only'?'CAT':'PART'].replace(/\{(\w+)\}/g,(_,k)=>values[k])
  if(status==='partial' && values.details===0){
    if(reason || values.skipped){
      message='已读到 {courses} 门目录，但未识别教学班入口、详情为零，窗口已自动关闭，暂无法排课，不用手动逐门点或重新登录。'.replace('{courses}',counts.courses)
      if(reason!=='unrecognized_button' && !values.skipped?.unrecognized_button)message=message.replace('但未识别教学班入口、','')
    }else{
      message='已读到 {courses} 门目录，详情为零，暂无法排课。'.replace('{courses}',counts.courses)
    }
  }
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
    atomic(out,'courses.json',{...data,source,counts,missing,result,scope:'当前列表，可能受筛选限制',saved_at:new Date().toISOString()})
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
async function collect(frame,out,watch,validate,stage=()=>{}) {
  const data=await catalog(frame)
  const initial=JSON.stringify(data)
  await sleep(850)
  check(validate() && initial===JSON.stringify(await catalog(frame)),'列表仍在变化')
  stage('catalog_read')
  if(watch==='batch'||watch==='pilot'){
    const {batch}=require('./batch.cjs')
    save(out,'browser',data,'running')
    let reason
    try{
      reason=await batch(frame,data,validate,()=>{
        save(out,'browser',data,'running')
        stage('detail_read')
      },{limit:watch==='pilot'?3:data.courses.length})
    }catch(e){
      if(e.code && /^E[A-Z]+$/.test(e.code))throw e
      reason=frame.page().isClosed()?'closed':e.name==='TimeoutError'?'timeout':
        e instanceof RangeError && /^[a-z_]+$/.test(e.message)?e.message:'detail_stopped'
    }
    return save(out,'browser',data,reason?'partial':undefined,reason)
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
async function openEntry(p,entry,stage){
  const vpn=()=>p.goto('https://onevpn.bnu.edu.cn/',{waitUntil:'commit',timeout:45000})
  if(entry==='vpn')return vpn()
  try {
    return await p.goto('https://ss.bnu.edu.cn/',{waitUntil:'commit',timeout:entry==='auto'?12000:45000})
  } catch(e) {
    const offline=e.name==='TimeoutError'||/net::ERR_(NAME_NOT_RESOLVED|CONNECTION_TIMED_OUT|TIMED_OUT|ADDRESS_UNREACHABLE)\b/.test(e.message)
    if(entry!=='auto'||!offline||p.isClosed()||!['about:blank','chrome-error://chromewebdata/'].includes(p.url()))throw e
    stage('fallback_onevpn')
    return vpn()
  }
}
async function live(ctx,out,watch,entry='auto',stage=()=>{}) {
  check(!watch && ['auto','direct','vpn'].includes(entry),'catalog_only')
  stage('waiting_for_consent')
  const choice=await consent(ctx,entry,typeof out==='function')
  if(choice)await ctx.routeWebSocket('**/*',ws=>ws.close())
  const p=await ctx.newPage()
  stage('opening')
  const response=await openEntry(p,entry,stage)
  check(response && response.ok(),'入口响应异常')
  stage('waiting_for_catalog')

  const deadline=Date.now()+600000
  while(Date.now()<deadline && ctx.pages().length) {
    await sleep(1000)
    let f
    try {
      const matches=[]
      for(const page of ctx.pages().filter(p=>trusted(p.url()))) {
        for(const candidate of page.frames().filter(f=>trusted(f.url()))) {
          if(await candidate.locator(grid+':visible').count()) matches.push(candidate)
        }
      }
      if(matches.length!==1) continue
      f=matches[0]
      if(!await f.locator(grid+' .el-table__fixed tbody tr').count() ||
          await f.locator('.el-loading-mask:visible').count()) continue
    } catch(e) {
      if(/detached|navigation|context was destroyed|has been closed/i.test(e.message)) continue
      throw e
    }
    stage('reading_catalog')
    const top=f.page().url(),url=f.url()
    return collect(f,out,choice,()=>trusted(top)&&trusted(url)&&f.page().url()===top&&f.url()===url&&!f.isDetached(),stage)
  }
  check(false,'未找到唯一课程列表')
}
async function main([out,flag,file,...rest]) {
  check(out && !out.startsWith('-') && !rest.length &&
    (flag==='--html'?file:!file && (!flag || flag==='--vpn' || flag==='--direct')),'参数错误')
  const {chromium}=require('./vendor/playwright-core')
  fs.mkdirSync(out,{mode:0o700})
  let browser,phase
  const stage=name=>{
    if(file || name==='detail_read')return
    phase=name
    atomic(out,'status.json',{status:'running',phase,updated_at:new Date().toISOString()})
  }
  try {
    stage('starting')
    for(const channel of ['msedge','chrome']) {
      try {browser=await chromium.launch({channel,headless:Boolean(file)});break} catch {}
    }
    check(browser,'未能启动独立 Edge 或 Chrome')
    const ctx=await browser.newContext({acceptDownloads:false,javaScriptEnabled:!file,serviceWorkers:'block'})
    ctx.setDefaultTimeout(6000)
    if(file) await offline(ctx,file,out)
    else await live(ctx,out,false,flag==='--vpn'?'vpn':flag==='--direct'?'direct':'auto',stage)
  }catch(e){
    if(!file && !fs.existsSync(path.join(out,'courses.json'))){
      const reason=phase==='waiting_for_consent'?'consent_not_completed':
        phase==='waiting_for_catalog'?'catalog_not_found':
        phase==='reading_catalog'?'catalog_validation_failed':'startup_failed'
      atomic(out,'status.json',{status:'stopped',phase,reason,updated_at:new Date().toISOString()})
    }
    throw e
  } finally {await browser?.close()}
}
module.exports={trusted,catalog,details,collect,live,openEntry,summary}
if(require.main===module) main(process.argv.slice(2)).catch(e=>{
  process.exitCode=1
  console.error(e instanceof RangeError?e.message:e.code==='EEXIST'?'请使用新的输出目录':
    e.code==='MODULE_NOT_FOUND'?'缺少 playwright-core':'页面或文件读取中断，请核对登录和页面结构')
})
