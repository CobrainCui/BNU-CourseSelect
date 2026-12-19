'use strict'
const fs=require('node:fs')
const path=require('node:path')
const {randomUUID}=require('node:crypto')
const {performance}=require('node:perf_hooks')
const base=path.join(require('node:os').homedir(),'.bnu-courses')
const id=new Date().toISOString().replace(/[:.]/g,'-')+'-'+randomUUID().slice(0,8)
const [mode='offline',input,...extra]=process.argv.slice(2)
if(!['offline','verify','replay','auto','direct'].includes(mode) ||
   extra.length || (['verify','replay'].includes(mode))!==Boolean(input)) process.exit(1)
const reportFile=path.join(base,'reports',id+'.json')
const start=performance.now()
const report={version:'0.6.13',id,mode,platform:process.platform,node:process.versions.node,
  status:'running',events:[]}
fs.mkdirSync(path.dirname(reportFile),{recursive:true,mode:0o700})
function stage(name){
  report.events.push({stage:name,ms:Math.round(performance.now()-start)})
  const tmp=reportFile+'.'+randomUUID()+'.tmp'
  fs.writeFileSync(tmp,JSON.stringify(report,null,2),{flag:'wx',mode:0o600})
  fs.renameSync(tmp,reportFile)
}
function verify(d){
  if(!Array.isArray(d.courses)||!d.courses.length) throw Error()
  const keys=new Set()
  let classes=0,meetings=0,missing=0,links=0
  for(const c of d.courses){
    if(!c.code||!c.name||keys.has(c.code)||!Number.isFinite(c.credit)) throw Error()
    keys.add(c.code)
    if(c.syllabus_url)links++
    const groups=Object.values(c.classes)
    if(c.details_partial!==undefined && (c.details_partial!==true || !groups.length))throw Error()
    if(!groups.length || c.details_partial===true)missing++
    for(const g of groups){
      if(!Array.isArray(g.meetings)||!g.meetings.length)throw Error()
      classes++
      meetings+=g.meetings.length
    }
  }
  const counts={courses:keys.size,classes,meetings,missing}
  for(const k of Object.keys(counts))if(d.counts[k]!==counts[k])throw Error()
  report.counts={...counts,links}
  const state=d.result?.status
  if(state!==undefined && !['catalog_only','partial','running','full'].includes(state))throw Error()
  if(state==='catalog_only' && classes>0)throw Error()
  if(state==='full' && missing)throw Error()
  const status=state==='catalog_only'||state==='running'?state:
    missing||state==='partial'?'partial':'full'
  report.coverage=status==='full'?'all_listed_courses_have_rows':status
  const {summary}=require('./browser.cjs')
  const {skipOrder}=require('./batch.cjs')
  const allowedReasons=new Set([...skipOrder,'entry_changed','row_index_changed','row_course_changed','term_changed','main_row_changed','action_column_changed','page_changed','unexpected_request','detail_request_failed','body_timeout','wrong_dialog','paginated','incomplete_dialog','close_changed','wrong_course','invalid_class','duplicate_identity','mixed_class','empty_detail','unexpected_status','closed','timeout','detail_stopped'])
  let skippedSum=0
  if(d.skipped!==undefined){
    if(!d.skipped || typeof d.skipped!=='object' || Array.isArray(d.skipped))throw Error()
    for(const k of skipOrder){
      const n=d.skipped[k]
      if(n!==undefined){
        if(!Number.isSafeInteger(n) || n<0)throw Error()
        skippedSum+=n
      }
    }
    if(skippedSum>(counts.courses-(counts.courses-missing)))throw Error()
  }
  const reason=typeof d.result?.reason==='string' && allowedReasons.has(d.result.reason)?d.result.reason:undefined
  if(reason){
    if(status!=='partial')throw Error()
    if(skipOrder.includes(reason) && !(d.skipped?.[reason]>0))throw Error()
  }
  report.result=summary(d,status,reason).result
}
async function launch(chromium,headless){
  for(const channel of ['msedge','chrome']){
    try{
      const browser=await chromium.launch({channel,headless})
      report.browser=channel
      return browser
    }catch{}
  }
  throw Error()
}
async function run(){
  stage('start')
  const {chromium}=require('./vendor/playwright-core')
  const {catalog,details,live}=require('./browser.cjs')
  stage('offline_browser')
  const browser=await launch(chromium,true)
  try{
    const p=await browser.newPage({offline:true,javaScriptEnabled:false})
    p.setDefaultTimeout(4000)
    const row=(values,n)=>'<tr>'+Array.from({length:n},(_,i)=>'<td>'+(values[i]??'')+'</td>').join('')+'</tr>'
    const grid=(name,html)=>'<div class="'+name+'"><table class="el-table__body">'+html+'</table></div>'
    const detail=t=>row(['','TEST01','样本','01','','10','0/0','10','2','','','甲','理论',t,t],18)
    await p.setContent('<span>选择收藏课程</span><span>收藏学年学期：2026-2027学年第二学期第1批次</span><div class="jxrwlist">'+
      grid('el-table__fixed',row(['1','[TEST01]样本'],14))+grid('el-table__body-wrapper',row(['','','北京','2'],14))+
      '</div><div class="el-dialog__wrapper"><div class="el-dialog__title">样本</div>'+
      grid('el-table__body-wrapper',detail('1周 一[1-2节]')+detail('2周 二[3-4节]'))+'</div>')
    const d=await catalog(p)
    const g=await details(p.locator('.el-dialog__wrapper'),d.courses[0])
    if(d.courses.length!==1||d.courses[0].credit!==2||Object.keys(g).length!==1||g['TEST01-01'].meetings.length!==2)throw Error()
    stage('offline_pass')
    if(mode==='offline'||mode==='replay'){
      report.simulated=true
      report.coverage='simulated'
      report.counts=await require('./simulate.cjs')(browser,input,stage)
      report.checks=['catalog_only','partial','full','stale','write','busy','button','mixed','none','pagination','row_match']
    }
  }finally{await browser.close()}
  if(mode==='verify'){
    stage('verify_snapshot')
    verify(JSON.parse(fs.readFileSync(input,'utf8')))
  }else if(!['offline','replay'].includes(mode)){
    stage('interactive_browser')
    const b=await launch(chromium,false)
    try{
      const ctx=await b.newContext({acceptDownloads:false,viewport:null,serviceWorkers:'block'})
      ctx.setDefaultTimeout(6000)
      await live(ctx,verify,false,mode,stage)
    }finally{await b.close()}
  }
  report.status=['partial','running'].includes(report.coverage)?report.coverage:'passed'
  process.exitCode=0
  stage('done')
  if(mode==='offline'){
    const {courses,classes}=report.counts
    const secs=((performance.now()-start)/1000).toFixed(1)
    const message='离线合成模拟自测通过（编号 '+id+'，阶段 已完成，用时 '+secs+'秒）：共 '+courses+' 门课、'+classes+' 个教学班、缺口 '+report.counts.missing+'，未读取真实选课数据。'
    console.log(JSON.stringify({id,status:report.status,counts:report.counts,message}))
  }else console.log(JSON.stringify({id,status:report.status,coverage:report.coverage,counts:report.counts,result:report.result}))
}
run().catch(e=>{
  report.status='failed'
  report.failedAt=report.events.at(-1)?.stage
  report.reason=e.name==='TimeoutError'?'timeout':/net::ERR_/.test(e.message)?'network':
    /closed/.test(e.message)?'closed':e.code==='MODULE_NOT_FOUND'?'dependency':'check_failed'
  if(e instanceof RangeError && /^[a-z_]{3,40}$/.test(e.message))report.reason=e.message
  stage('stopped')
  console.log(JSON.stringify({id,status:report.status,failedAt:report.failedAt,reason:report.reason}))
  process.exitCode=1
})

