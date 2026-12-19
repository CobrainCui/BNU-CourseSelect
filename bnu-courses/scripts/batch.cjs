'use strict'
const {setTimeout: sleep}=require('node:timers/promises')
const endpoint='/www/zy/xsxk/xk_xklist_xq'
const permitted=new Set(['pcid','xn','xqm','zfx','xkjd','jxjhid','_'])
const skipOrder=['incomplete_dialog','unrecognized_button','action_not_button','unsafe_action','ambiguous_action','no_button','inactive']
function ensure(ok,code){if(!ok)throw new RangeError(code)}
const denialCauses=['already_blocked','page_changed','out_of_scope','wrong_frame','wrong_origin',
  'other_path','wrong_method_or_resource','unsupported_form','invalid_parameters',
  'invalid_identity','no_active_course','second_request_in_slot','repeated_course']
const requestStages=['between_courses','activating_course','waiting_response','checking_dialog','closing_dialog']
const methods=['GET','POST','HEAD','OTHER'], resources=['xhr','fetch','document','script','stylesheet','image','font','media','other']
const parameterShapes=['unexpected_field','duplicate_field','invalid_value_shape']
function safeRouteDiagnostic(d){
  if(!d || !denialCauses.includes(d.cause) || !requestStages.includes(d.stage) ||
    !methods.includes(d.method) || !resources.includes(d.resource))return
  return {cause:d.cause,stage:d.stage,method:d.method,resource:d.resource,
    ...(d.cause==='invalid_parameters' && parameterShapes.includes(d.parameter_shape)?{parameter_shape:d.parameter_shape}:{})}
}
function inspectPlan(req,frame){
  try {
    const url=new URL(req.url()),page=new URL(frame.url())
    if(url.username||url.password||url.hash)return {cause:'out_of_scope'}
    const prefix=page.pathname.split('/www/')[0]
    const pathOk=url.pathname===endpoint ||
      (url.host==='onevpn.bnu.edu.cn' && page.pathname.includes('/www/') &&
       url.pathname===prefix+endpoint)
    if(req.frame()!==frame)return {cause:'wrong_frame'}
    if(url.origin!==page.origin)return {cause:'wrong_origin'}
    if(!pathOk)return {cause:'other_path'}
    if(!['xhr','fetch'].includes(req.resourceType()) || !['GET','POST'].includes(req.method()))
      return {cause:'wrong_method_or_resource'}
    const query=url.searchParams
    if(req.method()==='POST'){
      if(!/^application\/x-www-form-urlencoded\b/i.test(req.headers()['content-type']||''))return {cause:'unsupported_form'}
      for(const [k,v] of new URLSearchParams(req.postData()||''))query.append(k,v)
    }
    for(const [k,v] of query){
      const shape=!permitted.has(k)?'unexpected_field':query.getAll(k).length!==1?'duplicate_field':
        !/^[-\w.]{0,120}$/.test(v)?'invalid_value_shape':null
      if(shape)return {cause:'invalid_parameters',parameter_shape:shape}
    }
    const id=query.get('jxjhid')
    if(!/^[-\w]{1,100}$/.test(id||''))return {cause:'invalid_identity'}
    return {plan:id}
  }catch{return {cause:'out_of_scope'}}
}
function readPlan(req,frame){return inspectPlan(req,frame).plan}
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
    const choices=buttons.filter(b=>labels.includes(buttonName(b)) ||
      (buttonName(b)==="\u67e5\u770b" && b.classList.contains("el-button--text")))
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

const placeholderShapeKeys=['tables','rows','short','nominal','other_width','spanning','hidden','nested',
  'missing_course_cell','blank_course_cell','missing_class_cell','blank_class_cell']
async function placeholderShape(modal) {
  const cap=512
  let timer
  try{
    return await Promise.race([
      modal.evaluate((el,cap)=>{
        const selector='.el-table__body-wrapper table.el-table__body'
        const tables=el.querySelectorAll(selector)
        const rows=el.querySelectorAll(selector+' tbody tr')
        const shape={tables:Math.min(tables.length,cap),rows:Math.min(rows.length,cap),
          truncated:Number(rows.length>cap || tables.length>cap),
          short:0,nominal:0,other_width:0,spanning:0,hidden:0,nested:0,
          missing_course_cell:0,blank_course_cell:0,missing_class_cell:0,blank_class_cell:0}
        for(let i=0;i<shape.rows;i++){
          const row=rows[i],cells=row.cells,n=cells.length
          if(n<4)shape.short++
          else if(n===18)shape.nominal++
          else shape.other_width++
          for(let j=0;j<Math.min(n,64);j++){
            const cell=cells[j]
            if(cell.colSpan!==1 || cell.rowSpan!==1){shape.spanning++;break}
          }
          if(n>64)shape.truncated=1
          if(!row.getClientRects().length || ['hidden','collapse'].includes(getComputedStyle(row).visibility))
            shape.hidden++
          const enclosingCell=row.parentElement?.closest('td,th')
          if(enclosingCell && el.contains(enclosingCell))shape.nested++
          if(!cells[1])shape.missing_course_cell++
          else if(!cells[1].textContent.trim())shape.blank_course_cell++
          if(!cells[3])shape.missing_class_cell++
          else if(!cells[3].textContent.trim())shape.blank_class_cell++
        }
        return shape
      },cap,{timeout:300}),
      new Promise(resolve=>{timer=setTimeout(()=>resolve(null),300)})
    ])
  }catch{return null}finally{clearTimeout(timer)}
}
function addPlaceholderShape(data,shape){
  const totals=data.placeholder_shape??={observations:0,unknown:0,truncated:0}
  totals.observations++
  if(!shape || !placeholderShapeKeys.every(k=>Number.isSafeInteger(shape[k]) && shape[k]>=0 && shape[k]<=512)
      || ![0,1].includes(shape.truncated)){
    totals.unknown++
    return
  }
  totals.truncated+=shape.truncated
  for(const key of placeholderShapeKeys)totals[key]=(totals[key]||0)+shape[key]
}


const continuationKeys=['eligible_rows','co_blank','course_blank_only','class_blank_only','adjacent_to_anchor','after_anchor',
  'name_empty','name_exact','name_conflict','visible_fields_complete','no_match','ambiguous_match','unique_decoded_match',
  'match_other_class','duplicate_rendered','anchored_unique_nonrepeat']
async function continuationEvidence(modal,course,groups){
  const cap=512
  let timer
  try{
    const report=await Promise.race([
      modal.evaluate((el,cap)=>{
        const rows=el.querySelectorAll('.el-table__body-wrapper table.el-table__body tbody tr')
        if(rows.length>cap)return {truncated:1,rows:[]}
        const tables=new Map(), out=[]
        const needed=[1,2,3,11,12,13,14]
        for(const row of rows){
          const table=row.closest('table')
          const parentCell=row.parentElement?.closest('td,th')
          const cells=Array.from(row.cells)
          if(!table || !row.getClientRects().length || (parentCell && el.contains(parentCell)) ||
              cells.length!==18 || cells.some(c=>c.rowSpan!==1 || c.colSpan!==1)){
            out.push(null);continue
          }
          let hidden=false
          for(let n=row;n&&n!==el;n=n.parentElement){
            if(n.hasAttribute('hidden') || getComputedStyle(n).display==='none' ||
                ['hidden','collapse'].includes(getComputedStyle(n).visibility)){hidden=true;break}
          }
          if(hidden){out.push(null);continue}
          const text=needed.map(j=>cells[j].innerText.trim().replace(/\s+/g,' '))
          if(text.some(v=>v.length>512)){out.push(null);continue}
          if(!tables.has(table))tables.set(table,tables.size)
          out.push({table:tables.get(table),text})
        }
        return {truncated:0,rows:out}
      },cap,{timeout:300}),
      new Promise(resolve=>{timer=setTimeout(()=>resolve(null),300)})
    ])
    if(!report)return null
    if(report.truncated)return {truncated:1}
    const norm=v=>typeof v==='string'?v.trim().replace(/\s+/g,' '):''
    const key=(teacher,form,weekText,time)=>JSON.stringify([teacher,form,weekText,time])
    const byKey=new Map()
    let count=0
    for(const [code,g] of Object.entries(groups))for(const m of g.meetings){
      if(++count>2048)return {truncated:1}
      const fields=[m.teacher,m.form,m.week_period_text,m.time].map(norm)
      if(!(fields[0] && fields[2] && fields[3]))continue
      const complete=Boolean(norm(m.weeks) && Number.isInteger(Number(m.weekday)) &&
        Number(m.weekday)>=1 && Number(m.weekday)<=7 && norm(m.periods))
      const k=key(...fields)
      const matches=byKey.get(k)||[]
      // An incomplete schedule can still collide with the visible fingerprint.
      matches.push({code,complete})
      byKey.set(k,matches)
    }
    const stats=Object.fromEntries(continuationKeys.map(k=>[k,0]))
    let table=null,anchor=null,previousExplicit=false
    const renderedCounts=new Map(), candidates=[]
    for(const row of report.rows){
      if(!row || row.table!==table){table=row?.table??null;anchor=null;previousExplicit=false}
      if(!row)continue
      const [code,name,section,teacher,form,weekText,time]=row.text
      stats.eligible_rows++
      const fieldsComplete=Boolean(teacher && weekText && time)
      const fingerprint=fieldsComplete?key(teacher,form,weekText,time):null
      if(fingerprint)renderedCounts.set(fingerprint,(renderedCounts.get(fingerprint)||0)+1)
      if(!code && !section){
        stats.co_blank++
        if(!name)stats.name_empty++
        else if(name===course.name)stats.name_exact++
        else stats.name_conflict++
        if(anchor)stats.after_anchor++
        if(previousExplicit)stats.adjacent_to_anchor++
        previousExplicit=false
        if(!fieldsComplete)continue
        stats.visible_fields_complete++
        const matches=byKey.get(fingerprint)||[]
        if(!matches.length)stats.no_match++
        else if(matches.length!==1)stats.ambiguous_match++
        else if(!matches[0].complete)stats.no_match++
        else {
          stats.unique_decoded_match++
          if(anchor && matches[0].code!==anchor)stats.match_other_class++
          candidates.push({fingerprint,match:matches[0].code,anchor,nameOk:!name||name===course.name})
        }
        continue
      }
      if(!code)stats.course_blank_only++
      if(!section)stats.class_blank_only++
      const classKey=section.startsWith(course.code+'-')?section:course.code+'-'+section
      anchor=code===course.code && name===course.name && section && Object.hasOwn(groups,classKey)?classKey:null
      previousExplicit=!!anchor
    }
    for(const c of candidates){
      if(renderedCounts.get(c.fingerprint)!==1)stats.duplicate_rendered++
      else if(c.anchor===c.match && c.nameOk)stats.anchored_unique_nonrepeat++
    }
    return {...stats,truncated:0}
  }catch{return null}finally{clearTimeout(timer)}
}
function addContinuationEvidence(data,result){
  const totals=data.continuation_evidence??={observations:0,unknown:0,truncated:0}
  totals.observations++
  if(result?.truncated===1){totals.truncated++;return}
  if(!result || result.truncated!==0 || !continuationKeys.every(k=>Number.isSafeInteger(result[k]) && result[k]>=0 && result[k]<=512)){
    totals.unknown++
    return
  }
  for(const k of continuationKeys)totals[k]=(totals[k]||0)+result[k]
}

// A continuation inherits its class only when the visible time/location/teacher
// match one decoded meeting of the preceding, explicitly identified class.
function renderedClasses(shown,course,groups){
  const prefix=course.code+'-', keys=new Set()
  const norm=v=>typeof v==='string'?v.trim().replace(/\s+/g,' '):''
  ensure(shown.every(r=>!r.code || r.code===course.code),'wrong_course')
  const okAnchor=r=>!r.hidden && r.code===course.code && r.section
  const keyOf=s=>s.startsWith(prefix)?s:prefix+s
  if(!shown.length)return null
  // Preserve the established path for ordinary tables.
  if(shown.every(okAnchor)){
    for(const r of shown)keys.add(keyOf(r.section))
    return {keys,signature:JSON.stringify([...keys].sort())}
  }
  if(shown.length>512 || new Set(shown.map(r=>r.table)).size!==1)return null
  const decoded=new Map(), seen=new Map()
  const validFields=f=>f.length===4&&f[0]&&f[2]&&f[3]&&f.every(v=>v.length<=512)
  let n=0
  for(const [key,group] of Object.entries(groups))for(const m of group.meetings){
    if(++n>2048)return null
    const f=[m.teacher,m.form,m.week_period_text,m.time].map(norm)
    if(!validFields(f))continue
    const fp=JSON.stringify(f), list=decoded.get(fp)||[]
    list.push({key,usable:Boolean(norm(m.weeks)&&norm(m.periods)&&
      Number.isInteger(Number(m.weekday))&&Number(m.weekday)>=1&&Number(m.weekday)<=7)})
    decoded.set(fp,list)
  }
  for(const r of shown){
    if(r.hidden||!r.plain|| (r.name&&r.name!==course.name))return null
    const fp=JSON.stringify(r.fields.map(norm))
    seen.set(fp,(seen.get(fp)||0)+1)
  }
  let anchor=null
  const signature=[]
  for(const r of shown){
    if(okAnchor(r)){
      anchor=keyOf(r.section)
      if(!Object.hasOwn(groups,anchor)||r.name!==course.name)return null
      keys.add(anchor)
      signature.push([anchor,null])
      continue
    }
    if(r.code||r.section||!anchor)return null
    const f=r.fields.map(norm), fp=JSON.stringify(f), matches=decoded.get(fp)||[]
    if(!validFields(f)||seen.get(fp)!==1||matches.length!==1||
       !matches[0].usable||matches[0].key!==anchor)return null
    signature.push([anchor,fp])
  }
  return {keys,signature:JSON.stringify(signature)}
}

// Compare the already-rendered modal only. Never re-click or re-request.
async function dialogMatches(modal,course,groups,stillAllowed,captureEvidence=false) {
  const expected=Object.keys(groups)
  const deadline=Date.now()+2500
  let previous=null
  let terminal='loading'
  while(true) {
    ensure(stillAllowed(),'unexpected_request')
    ensure(await modal.count()===1,'page_changed')
    ensure((await modal.locator('.el-dialog__title').textContent()).trim().replace(/\s+/g,' ')===course.name,'wrong_dialog')
    ensure(!await modal.locator('.el-pagination:visible').count(),'paginated')
    let observed=null
    terminal='loading'
    if(!await modal.locator('.el-loading-mask:visible').count()) {
      const shown=await modal.locator('.el-table__body-wrapper table.el-table__body tbody tr').evaluateAll(list=>{
        const rows=[], tables=new Map()
        for(const row of list){
          const cells=Array.from(row.cells)
          let explicitlyHidden=false
          for(let el=row;el && !el.classList.contains('el-dialog__wrapper');el=el.parentElement){
            if(el.hasAttribute('hidden') || getComputedStyle(el).display==='none'){
              explicitlyHidden=true
              break
            }
          }
          const auxiliary=cells.length<4 || cells.some(c=>c.colSpan!==1 || c.rowSpan!==1)
          // Empty structural rows may be excluded only when the page explicitly does not render them.
          // Do not regard clipped/off-screen rows or hidden rows with data as auxiliary.
          if(explicitlyHidden && auxiliary && !row.textContent.trim())continue
          const table=row.closest("table")
          if(!tables.has(table))tables.set(table,tables.size)
          const val=i=>cells[i]?.textContent.trim()||""
          rows.push({code:val(1),name:val(2).replace(/\s+/g," "),section:val(3),hidden:explicitlyHidden,
            table:tables.get(table),plain:!!table&&cells.length===18&&!auxiliary,fields:[11,12,13,14].map(val)})
        }
        return rows
      })
      terminal=shown.length?'placeholder':'empty'
      const matched=renderedClasses(shown,course,groups)
      if(matched){
        const {keys,signature}=matched
        const confirmed=expected.filter(k=>keys.has(k))
        observed={signature,confirmed,shown:keys.size,
                  full:keys.size===expected.length && confirmed.length===expected.length}
      }
    }
    const stable=observed!==null && previous===observed.signature
    if(stable && observed.full)return observed
    if(Date.now()>=deadline){
      if(!observed){
        if(terminal==='empty'){
          const knownTable=await modal.locator('.el-table__body-wrapper table.el-table__body tbody').count().catch(()=>null)
          if(knownTable===0)terminal='table_unrecognized'
        }
        return {diagnostic:terminal,confirmed:[],
                placeholder_shape:terminal==='placeholder'?await placeholderShape(modal):undefined,
                continuation_evidence:terminal==='placeholder' && captureEvidence && stillAllowed()?await continuationEvidence(modal,course,groups):undefined}
      }
      if(!stable)return {diagnostic:'unstable',confirmed:[]}
      const diagnostic=observed.confirmed.length===0?'disjoint':
        observed.shown>observed.confirmed.length?'extra':'subset'
      return {...observed,diagnostic}
    }
    previous=observed?.signature??null
    await sleep(150)
  }
}

async function batch(frame,data,validate,checkpoint,options={}){
  const ctx=frame.page().context()
  const completed=new Set()
  let slot=null,blocked=false,requestStage='between_courses'
  // Only a single UI-initiated detail read may leave this isolated context at a time.
  const handler=async route=>{
    const req=route.request()
    const {plan,cause,parameter_shape}=inspectPlan(req,frame)
    // Discard a bounded same-frame side POST without ending the primary read.
    // It never reaches the server; the primary route's validation is unchanged.
    if(!blocked && slot && cause==='other_path' && req.method()==='POST' &&
      ['xhr','fetch'].includes(req.resourceType()) && validate() &&
      ['activating_course','waiting_response'].includes(requestStage) &&
      (slot.filtered||0)<2){
      slot.filtered=(slot.filtered||0)+1
      data.route_filtered=(data.route_filtered||0)+1
      return route.abort()
    }
    if(blocked || !slot || slot.req || !plan || completed.has(plan) || !validate()){
      if(!blocked){
        const method=req.method(),resource=req.resourceType()
        data.route_diagnostic=safeRouteDiagnostic({
          cause:cause || (!slot?'no_active_course':slot.req?'second_request_in_slot':completed.has(plan)?'repeated_course':'page_changed'),
          stage:requestStage,parameter_shape,
          method:methods.includes(method)?method:'OTHER',
          resource:resources.includes(resource)?resource:'other'
        })
      }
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
  const sample=options.diagnostic===true?{attempted:0,complete:0,misses:0,cap:12}:null
  if(sample)data.diagnostic_sample=sample
  const count=Math.min(data.courses.length,options.limit??data.courses.length,sample?.cap??Infinity)
  let cooldown=false
  data.skipped={}
  for(let i=0;i<count;i++){
    if(sample && sample.complete>=2 && sample.misses>=2)break
    const course=data.courses[i]
    if(cooldown && !options.fixture)await sleep(3000)
    cooldown=false
    ensure(!blocked && validate() && !await modal.count(),'page_changed')
    // Recheck after the awaited modal read: the page or route gate can change during it.
    ensure(!blocked && validate(),'page_changed')
    if(sample){
      // Record the row start locally before any click/request; an interrupted row is not a miss.
      sample.attempted++
      checkpoint(i)
      ensure(!blocked && validate(),'unexpected_request')
    }
    let timer
    const response=new Promise(resolve=>{slot={resolve}})
    try{
      requestStage='activating_course'
      const action=await activate(frame,i,course,data.term)
      if(action!==true){
        ensure(!blocked && !slot.req && validate(),'unexpected_request')
        data.skipped[action]=(data.skipped[action]||0)+1
        if(sample){sample.misses++;checkpoint(i+1)}
        continue
      }
      cooldown=true
      requestStage='waiting_response'
      const res=await Promise.race([response,new Promise(resolve=>{timer=setTimeout(()=>resolve(null),timeout)})])
      ensure(!blocked,'unexpected_request')
      ensure(res?.status()===200,'detail_request_failed')
      const payload=await Promise.race([res.json(),new Promise((_,reject)=>{
        clearTimeout(timer)
        timer=setTimeout(()=>reject(new RangeError('body_timeout')),timeout)
      })])
      const groups=decode(payload,course,slot.plan)
      completed.add(slot.plan)
      slot=null
      requestStage='checking_dialog'
      await modal.locator('.el-dialog__title').waitFor({timeout})
      const observed=await dialogMatches(modal,course,groups,()=>!blocked && validate(),Boolean(sample))
      requestStage='closing_dialog'
      const dismiss=modal.locator('button.el-dialog__headerbtn[aria-label="Close"]')
      ensure(!blocked && validate() && await dismiss.count()===1,'close_changed')
      ensure(await dismiss.evaluate(b=>{if(b.form || b.closest('a'))return false;b.click();return true}),'close_changed')
      await modal.waitFor({state:'hidden',timeout})
      ensure(!blocked && validate(),'unexpected_request')
      if(observed?.full){
        course.classes=groups
        if(sample)sample.complete++
      }else {
        if(sample)sample.misses++
        if(observed?.confirmed.length){
          // Preserve only the same-course rows confirmed by both independent views.
          course.classes=Object.fromEntries(observed.confirmed.map(k=>[k,groups[k]]))
          course.details_partial=true
        }
        data.skipped.incomplete_dialog=(data.skipped.incomplete_dialog||0)+1
        if(observed?.diagnostic){
          data.detail_diagnostics??={}
          data.detail_diagnostics[observed.diagnostic]=(data.detail_diagnostics[observed.diagnostic]||0)+1
        }
        if(observed?.diagnostic==='placeholder')addPlaceholderShape(data,observed.placeholder_shape)
        if(sample && observed?.diagnostic==='placeholder')addContinuationEvidence(data,observed.continuation_evidence)
        data.detail_alignment??=[]
        if(data.detail_alignment.length<8)data.detail_alignment.push(
          {expected: Object.keys(groups).length, displayed: observed?.shown??null, verified: observed?.confirmed.length??0})
      }
      checkpoint(i+1)
    }finally{clearTimeout(timer);slot=null;requestStage='between_courses'}
  }
  ensure(!blocked && validate(),'unexpected_request')
  if(Object.keys(data.skipped).length) return Object.keys(data.skipped).sort((a,b)=>data.skipped[b]-data.skipped[a] || skipOrder.indexOf(a)-skipOrder.indexOf(b))[0]
  // Deliberately leave the deny-by-default route active until the temporary context closes.
}
module.exports={batch,decode,readPlan,skipOrder,safeRouteDiagnostic}
