import json,os
from pathlib import Path
from sources import curriculum,workbook,transcript
from courses import read,require

# Each run has a fresh directory. Avoid rename/delete privileges in agent sandboxes.
def save(path,data):
    with path.open("x",encoding="utf8") as f:
        json.dump(data,f,ensure_ascii=False,indent=1)

def new_dir(out):
    # Windows inherits the private workspace ACL including restricted app identities.
    out.mkdir(mode=0o777 if os.name=="nt" else 0o700,parents=True,exist_ok=False)

from planner import run,slots,DAYS,LEVELS

def esc(x):
    return str(x).replace('|','／').replace('\n',' ').replace('<','＜').replace('>','＞').replace('[','［').replace(']','］')

def provisional(r):
    return bool(r.get('audit_warnings')) or r.get('draft') or not r.get('rules_confirmed') or any(
        b['target'] is None for b in r['ledger'].values())

def credit_gaps(result):
    scheduled_modules = {course['module'] for course in result['selected']}
    return {
        module: dict(planned=balance['planned'], future_gap=balance['future_gap'],
                     has_planned_courses=module in scheduled_modules)
        for module, balance in result['ledger'].items()
        if balance['future_gap'] != 0
    }

def render(r):
    lines=['# 周课表%s · 第%s学期'%('（草案·待核实）' if provisional(r) else '',r['semester'])]
    grid={}
    def add(s,label):
        for w,d,p in s:grid.setdefault((d,p),{}).setdefault(label,set()).add(w)
    for t in r['blocked']:add(slots({'time':t})[0],'预留')
    virtual=[]
    for x in r['selected']:
        add(x['slots'],x['name']+' '+x['group'].split('-')[-1])
        if x['virtual']:virtual.append(x['name']+' '+'，'.join(x['virtual']))
    days=max([5]+[k[0] for k in grid])
    lines+=['|节次|'+'|'.join('周'+d for d in DAYS[:days])+'|','|---'*(days+1)+'|']
    def span(ws):
        seg=[]
        for w in sorted(ws):
            if seg and seg[-1][-1]+1==w:seg[-1].append(w)
            else:seg.append([w])
        return ','.join(str(x[0]) if len(x)==1 else f'{x[0]}–{x[-1]}' for x in seg)+'周'
    for p in range(1,max([12]+[k[1] for k in grid])+1):
        lines.append('|'+str(p)+'|'+'|'.join('；'.join(esc(k)+' '+span(v) for k,v in grid.get((d,p),{}).items()) for d in range(1,days+1))+'|')
    if virtual:lines+=['','虚拟或不排时间 · '+esc('；'.join(virtual))]
    lines+=['','## 选课清单','|层级|课程代码 / 班号|课程|教师|时段与地点|限选|属性|','|---|---|---|---|---|---|---|']
    for x in sorted(r['selected']+r['alternatives'],key=lambda v:LEVELS.index(v['level'])):
        fallback=x in r['alternatives']
        row=['稳妥平替（替换 '+x['replaces']+'）' if fallback else x['level'],x['group'],x['name'],'、'.join(x['teachers']),
            '；'.join(x['times']),x['limit'],' · '.join(filter(None,[x['window'],x['label'],*x['tags']]))]
        lines.append('|'+'|'.join(map(esc,row))+'|')
    for k in r['cross']:lines.append('|待开放跨选|'+esc(k)+'|待核实|—|—|—|不计入|')
    for x in r['selected']:
        if 'future' in x:
            vals=[f"第{y['semester']}学期 {y['code']} {y['name']} {y['credit']:g}分" for y in x['future']]
            lines+=['',esc(x['code']+' 同模块后续定向候选 · '+('；'.join(vals) or '无已核实替代')+'，须核对剩余学分与实际开放')]
    lines+=['','## 学分区间',f"冲刺全落空 {r['credits'][0]:g} — 全中 {r['credits'][1]:g} 学分，前提为其余班次均选中。"]
    if r['guide']:lines.append('指导区间 '+'–'.join(map(str,r['guide'])))
    lines+=['','|模块|要求|已修|在修|本次计划|预计剩余|','|---|---|---|---|---|---|']
    def fmt(v):return '待核实' if v is None else f'{v:g}'
    for k,b in r['ledger'].items():
        lines.append('|'+esc(k)+'|'+'|'.join(fmt(b[n]) for n in ('target','done','taking','planned','future_gap'))+'|')
    if r.get('assumed'):
        lines+=['','假设已修（仅防重排，未计入真实已修学分，共%d门，待核实）：%s'%(len(r['assumed']),esc('、'.join(r['assumed'])))]
    lines+=['','待核实 · '+esc('；'.join(r['notes']) or '以教务最终认定为准')]
    return '\n'.join(lines)

def planning_catalog(catalog):
    raw=read(catalog)
    # Diagnostics are never a planning input, even if a future caller exports them.
    result = raw.get('result') if isinstance(raw, dict) else None
    require(not (isinstance(raw, dict) and 'diagnostic_sample' in raw or
                 isinstance(result, dict) and 'diagnostic_sample' in result),
            '诊断样本不能用于排课')
    if isinstance(raw,dict) and raw.get('source')=='browser':
        # Only completed local browser captures can feed planning; a stopped run
        # may still have an earlier snapshot on disk.
        error='在线采集未完整获取教学班详情，暂无法排课'
        try:
            status=read(catalog.with_name('status.json'))
        except (OSError, ValueError):
            raise ValueError(error) from None
        rows=raw.get('courses')
        require(isinstance(status,dict) and 'diagnostic_sample' not in status and status.get('status')=='full'
                and status==raw.get('result') and not status.get('reason')
                and isinstance(rows,list) and rows
                and status.get('courses')==status.get('details')==len(rows)
                and not raw.get('missing') and status.get('missing')==0
                and all(isinstance(c,dict) and isinstance(c.get('classes'),dict)
                        and c['classes'] and not c.get('details_partial') for c in rows)
                and status.get('classes')==sum(len(c['classes']) for c in rows),
                error)
        groups = [group for course in rows for group in course['classes'].values()]
        require(all(isinstance(g, dict) and isinstance(g.get('meetings'), list) and
                    g['meetings'] and all(isinstance(m, dict) and
                        all(isinstance(m.get(field), str) for field in ('time', 'week_period_text'))
                        for m in g['meetings'])
                    for g in groups) and
                type(status.get('meetings')) is int and
                status['meetings'] == sum(len(g['meetings']) for g in groups), error)
    return raw


def cached_sources(pdf,catalog,old,out,prepare):
    import gzip,hashlib
    limit=32*1024*1024
    def digest(data):return hashlib.sha256(data).hexdigest()
    def key():
        return [digest(p.read_bytes()) for p in (Path(__file__),Path(__file__).with_name('sources.py'),
                Path(__file__).with_name('courses.py'),pdf,catalog)]
    input_json=catalog.suffix.lower()=='.json'
    capture_or_input=planning_catalog(catalog) if input_json else None
    new_dir(out)
    enabled=pdf.suffix.lower()=='.pdf' and catalog.suffix.lower()=='.xlsx'
    ids=key() if enabled else None
    target=out/'inputs.json.gz'
    if enabled and old:
        base=old[0].parent
        try:
            info=read(base/'source-check.json')['cache']
            source=base/target.name
            if info['inputs']==ids and source.stat().st_size<=limit:
                data=source.read_bytes()
                if digest(data)==info['sha256']:
                    import io
                    with gzip.GzipFile(fileobj=io.BytesIO(data)) as f:
                        plan,raw=json.loads(f.read(limit+1))
                    if isinstance(raw.get('courses'),list):
                        target.write_bytes(data)
                        return plan,raw,info,True
        except (OSError,ValueError,KeyError,TypeError,AttributeError,EOFError):pass
    if prepare:prepare()
    plan=curriculum(pdf,out) if pdf.suffix.lower()=='.pdf' else read(pdf)
    raw=capture_or_input if input_json else workbook(catalog)
    info=None
    if enabled and not any(out.glob('*.png')) and ids==key():
        payload=json.dumps([{k:plan[k] for k in ('records','issues','total')},raw],ensure_ascii=False,separators=(',',':')).encode()
        if len(payload)<=limit:
            data=gzip.compress(payload,compresslevel=1,mtime=0)
            target.write_bytes(data)
            info=dict(inputs=ids,sha256=digest(data))
    return plan,raw,info,False


REPLIES={'FIRST': '已为你生成 {count} 门课的排课建议，{credits}。{risk} 查看方案：{link}，确认后请本人去教务系统选课。', 'CHANGE': '已更新调班建议：{changes}{lock_note}，{credits}。{risk} 查看方案：{link}，确认后请本人去教务系统选课。', 'RANGE': '其余课都选上时，冲刺课全落空 {low} 学分、全中 {high} 学分', 'FIXED': '共 {high} 学分', 'RISK': '含草案或待核实项，记得先核对。'}
CHAT_NAMES={
    '毛泽东思想和中国特色社会主义理论体系概论':'毛概',
    '习近平新时代中国特色社会主义思想概论':'习概',
    '马克思主义基本原理':'马原',
    '马克思主义基本原理概论':'马原',
    '中国近现代史纲要':'纲要',
    '思想道德与法治':'思修',
    '思想道德修养与法律基础':'思修',
}

def chat_name(item):
    name=esc(item['name']).replace('\r',' ').replace('\t',' ')
    return CHAT_NAMES.get(''.join(name.split()),name)

def course_cards(selected):
    cards=[]
    for x in selected:
        days=sorted({d for _,d,_ in x['slots']})
        if not days:tag='同步要求待核实'
        elif any(p==1 for _,_,p in x['slots']):tag='早八'
        else:tag='、'.join('周'+DAYS[d-1] for d in days)
        cards.append((x['group'],chat_name(x),tag))
    return cards

def student_reply(result,previous):
    summary=reply_summary(result,previous)
    listing='、'.join(f'{name}[{tag}]' for _,name,tag in course_cards(result['selected']))
    return '\n\n'.join(filter(None,(summary,listing)))

def reply_summary(result,previous):
    import re
    def label(x):
        return re.sub(r'[^一-鿿a-zA-Z0-9（）() /＋·_-]','',chat_name(x))[:40]+' '+re.sub(r'[^a-zA-Z0-9/_-]','',x['group'])[:28]
    def diff(items,key):
        return '、'.join(label(x) for x in items if x['group'] in result['delta'][key])
    removed=diff((previous or {}).get('selected',[]),'removed')
    added=diff(result['selected'],'added')
    changes=' → '.join(x or '—' for x in (removed,added)) if removed or added else '无变动'
    lock_note=f"（已保留 {len(result['locked'])} 门锁课）" if result.get('locked') else ''
    risks=[]
    if previous:
        delta=[new-old for new,old in zip(result['credits'],previous['credits'])]
        if result.get('draft'):risks.append(changes+lock_note)
        risks.append(f'学分变化（下限 {delta[0]:+g}，上限 {delta[1]:+g}）' if any(delta) else '学分不变')
    if result.get('guide') and result['credits'][1]<result['guide'][0]:
        risks.append(f"距指导下限还差 {result['guide'][0]-result['credits'][1]:g} 学分")
    if result.get('cross'):risks.append('跨选待开放，学分不计入')
    if any(not x['slots'] for x in result['selected']):risks.append('虚拟或无固定时段需另核同步要求')
    risks.extend(result.get('audit_warnings',[]))
    if result['unresolved']:risks.append('未排入 '+str(len(result['unresolved']))+' 门')
    if result['pending_history']:risks.append('已修待核实 '+str(len(result['pending_history']))+' 门')
    if (result.get('source_summary') or {}).get('class_field_gaps'):risks.append('部分教学班存在缺字段')
    if result['notes'] and not result.get('draft'):risks.append(REPLIES['RISK'])
    risks.append('请核对培养方案与当期教务通知，余量不保必选')
    low,high=result['credits']
    if not result['selected']:
        parts=list(result.get('audit_warnings',[]))
        if result['unresolved']:parts.append('未排入 '+str(len(result['unresolved']))+' 门必选')
        if result['pending_history']:parts.append('已修待核实 '+str(len(result['pending_history']))+' 门')
        if result['rejected']:parts.append(str(len(result['rejected']))+' 门班次因时间或数据缺项未入表')
        prefix='【草案·待核实】' if provisional(result) else ''
        tail='（仅基于假设前置已修，须补齐真实已修后核实）。' if result.get('assumed') else '（请核对目标学期与规则、已修记录）。'
        details='：'+'，'.join(parts) if parts else ''
        return f"{prefix}暂未排出课表{details}{tail} 查看详情：[周课表](schedule.md)"
    if result.get('draft'):
        through=result.get('assumed_through')
        tag=f'（按前{through}学期基础必修已修假设，未核清真实已修与毕业学分）' if through is not None else '（模块学分下限待核实）'
        base=f"【草案·待核实】已为你生成 {len(result['selected'])} 门课的排课骨架，{REPLIES['FIXED' if low==high else 'RANGE'].format(low=f'{low:g}',high=f'{high:g}')}{tag}。"
        return f"{base}{''.join(x if x.endswith('。') else x+'。' for x in risks)} 查看方案：[周课表](schedule.md)，确认规则与已修后再由本人去教务系统选课。"
    prefix='【草案·待核实】' if provisional(result) else ''
    return prefix+REPLIES['CHANGE' if previous else 'FIRST'].format(
        count=len(result['selected']),changes=changes,lock_note=lock_note,credits=REPLIES['FIXED' if low==high else 'RANGE'].format(low=f'{low:g}',high=f'{high:g}'),
        risk=''.join(x if x.endswith('。') else x+'。' for x in risks),link='[周课表](schedule.md)')

def assumed_courses(plan,through):
    require(1<=through<=7,'假设完成学期须在 1–7 之间')
    codes=[];details=[]
    for r in plan['records']:
        cat=r.get('category','')+r.get('module','')
        wins=r.get('windows') or {}
        if ('必修' in cat and '选修' not in cat and wins and
            all(w.get('type')=='定向数字' and s.isdecimal() and int(s)<=through for s,w in wins.items())):
            if r['code'] not in codes:
                codes.append(r['code'])
                details.append(dict(code=r['code'],name=r['name'],credit=r['credit'],module=r['module'],
                                    semesters=sorted(int(s) for s in wins)))
    return codes,details

def infer_semester(history):
    if any(h.get('status')=='taking' for h in history):
        raise ValueError('含在修记录且目标学期未指定，请补充 --semester')
    done=[]
    for h in history:
        if h.get('status')=='done':
            s=str(h.get('semester','')).strip()
            require(s.isdecimal() and 1<=int(s)<=8,'已修记录存在缺失或越界学期，请补充 --semester')
            done.append(int(s))
    require(done,'已修记录缺少学期列，请补充 --semester')
    term=max(done)+1
    require(1<=term<=8,'推断学期超出 1–8，请补充 --semester')
    return term

def summarize_sources(plan,raw):
    counts={}
    gaps=[]
    total_non_syllabus=0
    for item in raw.get('issues',[]):
        code=item[0] if len(item)>0 else ''
        kind=item[1] if len(item)>1 else 'unknown'
        counts[kind]=counts.get(kind,0)+1
        if kind!='syllabus':
            total_non_syllabus+=1
            if len(gaps)<30:gaps.append({'code':code,'field':kind})
    return dict(plan_issues=len(plan.get('issues',[])),course_issue_counts=counts,
                non_syllabus_issue_total=total_non_syllabus,class_field_gaps_truncated=total_non_syllabus>len(gaps),
                class_field_gaps=gaps)

def execute(cmd,args,prepare=None):
    if cmd=='extract':
        file,out,*scan=args
        new_dir(out)
        result=curriculum(file,out,read(scan[0]) if scan else None)
        save(out/'plan.json',result)
        print('records',len(result['records']),'issues',len(result['issues']));return
    if cmd=='import':
        file,out=args
        new_dir(out)
        data=workbook(file);save(out/'courses.json',data);print(data['counts']);return
    if cmd=='draft':
        opts=args
        pdf,catalog,out=opts['pdf'],opts['catalog'],opts['out']
        old=[opts['old']] if opts.get('old') else []
        previous=read(old[0]) if old else None
        require(previous or not (opts.get('unlock') or opts.get('unblock')),'解除限制需要旧方案')
        history_path=opts.get('history')
        through=opts.get('assume_through')
        if opts.get('max_credits') is not None:
            import math
            mc=float(opts['max_credits'])
            require(math.isfinite(mc) and 0<mc<=60,'学分上限须为 0–60 之间的有限数值')
        if opts.get('semester') is not None:
            term=int(opts['semester'])
            require(1<=term<=8,'目标学期须在 1–8 之间')
            if through is not None:require(through<term,'假设完成学期须早于目标学期')
            history=[]
        elif through is not None:
            require(1<=through<=7,'假设完成学期须在 1–7 之间')
            term=through+1
            history=[]
        else:
            if history_path and history_path.suffix.lower()=='.xlsx' and prepare:prepare()
            history=transcript(history_path) if history_path else []
            term=infer_semester(history)
        if previous:require(previous['semester']==str(term),'跨学期调整')
        plan,raw,cache,hit=cached_sources(pdf,catalog,old,out,prepare)
        if history_path and not history:
            if hit and history_path.suffix.lower()=='.xlsx' and prepare:prepare()
            history=transcript(history_path)
        assumed=[];assumed_details=[]
        if through is not None:
            assumed,assumed_details=assumed_courses(plan,through)
        targets={r['module']:None for r in plan['records'] if r.get('module')}
        require(targets,'未从培养方案识别出可用模块')
        cfg=dict(semester=term,targets=targets,subtotals={},draft=True,assumed=assumed,
                 uncertainties=['草案模式生成：各模块学分下限待核实'+('，且未核对真实已修记录' if through is not None else '')])
        if through is not None:
            cfg['assume_through']=through
            if not assumed:cfg['uncertainties'].append(f'未识别到明确标为第1–{through}学期前定向必修的课程')
        for k in ('blocked','soft','dislike','avoid_tags','prefer','reach','backup','exclude','lock'):
            if opts.get(k):cfg[k]=list(opts[k])
        if opts.get('max_credits') is not None:cfg['max_credits']=mc
        if previous:
            require(previous['semester']==str(cfg['semester']),'跨学期调整')
            for key,prior,remove in [('blocked','blocked','unblock'),('lock','locked','unlock')]:
                original=previous.get(prior,[])
                discard=set(opts.get(remove,[]))
                require(discard.issubset(original) and not discard.intersection(cfg.get(key,[])),
                        '要解除的限制不存在或与本轮要求矛盾')
                keep=[v for v in original if v not in discard]
                cfg[key]=list(dict.fromkeys(keep+cfg.get(key,[])))
        result=run(plan,raw,history,cfg,previous)
        result['credit_gaps']=credit_gaps(result)
        summary=summarize_sources(plan,raw)
        result['source_summary']=summary
        if summary['class_field_gaps']:
            result['notes'].append('部分教学班缺少时间/教师等字段，已保守按缺项提示，切勿脑补为空排或不开课')
        save(out/'draft-profile.json',cfg)
        save(out/'source-check.json',dict(cache=cache,cache_hit=hit,source_summary=summary,plan_records=plan['records'],total=plan.get('total'),
              plan_issues=plan.get('issues'),course_issues=raw.get('issues',[]),sheets=raw.get('sheets',{}),
              draft=True,assumed_details=assumed_details))
        (out/'schedule.md').write_text(render(result),encoding='utf8')
        (out/'reply.md').write_text(student_reply(result,previous),encoding='utf8')
        save(out/'result.json',result)
        print(json.dumps(dict(draft=True,semester=term,assumed=len(assumed),cache_hit=hit,selected=len(result['selected']),
                              credits=result['credits'],unresolved=len(result['unresolved']),issues=len(result['notes']),
                              class_field_gaps=len(summary['class_field_gaps']),
                              changes={k:len(v) for k,v in result['delta'].items()})))
        return
    pdf,catalog,done,profile,out,*old=args
    cfg=read(profile)
    previous=read(old[0]) if old else None
    if previous:require(previous['semester']==str(cfg['semester']),'跨学期调整')
    plan,raw,cache,hit=cached_sources(pdf,catalog,old,out,prepare)
    if hit and done.suffix.lower()=='.xlsx' and prepare:prepare()
    history=transcript(done)
    for c in raw['courses']:
        for key in ['review','syllabus']:
            text=cfg.get(key,{}).get(c['code'])
            if text:c[key]=text
    result=run(plan,raw,history,cfg,previous)
    result['credit_gaps']=credit_gaps(result)
    summary=summarize_sources(plan,raw)
    result['source_summary']=summary
    if summary['class_field_gaps']:
        result['notes'].append('部分教学班缺少时间/教师等字段，已保守按缺项提示，切勿脑补为空排或不开课')
    save(out/'source-check.json',dict(cache=cache,cache_hit=hit,source_summary=summary,plan_records=plan['records'],total=plan.get('total'),plan_issues=plan.get('issues'),
          course_issues=raw.get('issues',[]),sheets=raw.get('sheets',{})))
    (out/'schedule.md').write_text(render(result),encoding='utf8')
    (out/'reply.md').write_text(student_reply(result,previous),encoding='utf8')
    save(out/'result.json',result)
    print(json.dumps(dict(cache_hit=hit,selected=len(result['selected']),credits=result['credits'],unresolved=len(result['unresolved']),
                       issues=len(result['notes']),class_field_gaps=len(summary['class_field_gaps']),
                       changes={k:len(v) for k,v in result['delta'].items()})))
