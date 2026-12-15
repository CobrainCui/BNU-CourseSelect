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

def render(r):
    lines=['# 周课表%s · 第%s学期'%('（草案·待核实）' if r.get('draft') else '',r['semester'])]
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

def cached_sources(pdf,catalog,old,out,prepare):
    import gzip,hashlib
    limit=32*1024*1024
    def digest(data):return hashlib.sha256(data).hexdigest()
    def key():
        return [digest(p.read_bytes()) for p in (Path(__file__),Path(__file__).with_name('sources.py'),
                Path(__file__).with_name('courses.py'),pdf,catalog)]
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
    raw=read(catalog) if catalog.suffix.lower()=='.json' else workbook(catalog)
    info=None
    if enabled and not any(out.glob('*.png')) and ids==key():
        payload=json.dumps([{k:plan[k] for k in ('records','issues','total')},raw],ensure_ascii=False,separators=(',',':')).encode()
        if len(payload)<=limit:
            data=gzip.compress(payload,compresslevel=1,mtime=0)
            target.write_bytes(data)
            info=dict(inputs=ids,sha256=digest(data))
    return plan,raw,info,False


REPLIES={'FIRST': '已为你生成 {count} 门课的排课建议，{credits}。{risk} 查看方案：{link}，确认后请本人去教务系统选课。', 'CHANGE': '已更新调班建议：{changes}，{credits}。{risk} 查看方案：{link}，确认后请本人去教务系统选课。', 'RANGE': '其余课都选上时，冲刺课全落空 {low} 学分、全中 {high} 学分', 'FIXED': '共 {high} 学分', 'RISK': '标有待确认的内容记得先核对一下。'}
def student_reply(result,previous):
    import re
    def label(x):
        return re.sub(r'[^一-鿿a-zA-Z0-9（）() /＋·_-]','',x['name'])[:40]+' '+re.sub(r'[^a-zA-Z0-9/_-]','',x['group'])[:28]
    def diff(items,key):
        return '、'.join(label(x) for x in items if x['group'] in result['delta'][key])
    removed=diff((previous or {}).get('selected',[]),'removed')
    added=diff(result['selected'],'added')
    changes=' → '.join(x or '—' for x in (removed,added)) if removed or added else '无变动'
    risks=[]
    if result['unresolved']:risks.append('未排入 '+str(len(result['unresolved']))+' 门')
    if result['pending_history']:risks.append('已修待核实 '+str(len(result['pending_history']))+' 门')
    if result['notes']:risks.append(REPLIES['RISK'])
    low,high=result['credits']
    if not result['selected']:
        parts=[]
        if result['unresolved']:parts.append('未排入 '+str(len(result['unresolved']))+' 门必选')
        if result['pending_history']:parts.append('已修待核实 '+str(len(result['pending_history']))+' 门')
        if result['rejected']:parts.append(str(len(result['rejected']))+' 门班次因时间或数据缺项未入表')
        if not parts:parts.append('当前学期未匹配到可排开课班次')
        prefix='【草案·待核实】' if result.get('draft') else ''
        tail='（仅基于假设前置已修，须补齐真实已修后核实）。' if result.get('assumed') else '（请核对目标学期与规则、已修记录）。'
        return f"{prefix}暂未排出课表：{'，'.join(parts)}{tail} 查看详情：[周课表](schedule.md)"
    if result.get('draft'):
        through=result.get('assumed_through')
        tag=f'（按前{through}学期基础必修已修假设，未核清真实已修与毕业学分）' if through else '（模块学分下限待核实）'
        base=f"【草案·待核实】已为你生成 {len(result['selected'])} 门课的排课骨架，{REPLIES['FIXED' if low==high else 'RANGE'].format(low=f'{low:g}',high=f'{high:g}')}{tag}。"
        return f"{base}{''.join(x if x.endswith('。') else x+'。' for x in risks)} 查看方案：[周课表](schedule.md)，确认规则与已修后再由本人去教务系统选课。"
    return REPLIES['CHANGE' if previous else 'FIRST'].format(
        count=len(result['selected']),changes=changes,credits=REPLIES['FIXED' if low==high else 'RANGE'].format(low=f'{low:g}',high=f'{high:g}'),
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
        plan,raw,cache,hit=cached_sources(pdf,catalog,old,out,prepare)
        history_path=opts.get('history')
        if hit and history_path and history_path.suffix.lower()=='.xlsx' and prepare:prepare()
        history=transcript(history_path) if history_path else []
        through=opts.get('assume_through')
        if opts.get('semester') is not None:
            term=int(opts['semester'])
            require(1<=term<=8,'目标学期须在 1–8 之间')
            if through is not None:require(through<term,'假设完成学期须早于目标学期')
        elif through is not None:
            require(1<=through<=7,'假设完成学期须在 1–7 之间')
            term=through+1
        else:
            term=infer_semester(history)
        assumed=[];assumed_details=[]
        if through is not None:
            assumed,assumed_details=assumed_courses(plan,through)
        targets={r['module']:None for r in plan['records'] if r.get('module')}
        require(targets,'未从培养方案识别出可用模块')
        cfg=dict(semester=term,targets=targets,subtotals={},draft=True,assumed=assumed,
                 uncertainties=['草案模式生成：各模块学分下限（targets）待核实'+('，且未核对真实已修记录' if through is not None else '')])
        if through is not None:
            cfg['assume_through']=through
            if not assumed:cfg['uncertainties'].append(f'未识别到明确标为第1–{through}学期前定向必修的课程')
        for k in ('blocked','soft','dislike','avoid_tags','prefer','reach','backup','exclude','lock'):
            if opts.get(k):cfg[k]=list(opts[k])
        if opts.get('max_credits') is not None:
            import math
            mc=float(opts['max_credits'])
            require(math.isfinite(mc) and 0<mc<=60,'学分上限须为 0–60 之间的有限数值')
            cfg['max_credits']=mc
        previous=read(old[0]) if old else None
        if previous:
            require(previous['semester']==str(cfg['semester']),'跨学期调整')
            if cfg.get('lock'):
                cfg['lock']=sorted((set(previous.get('locked',[]))|set(cfg['lock']))-set(cfg.get('exclude',[])))
        result=run(plan,raw,history,cfg,previous)
        save(out/'draft-profile.json',cfg)
        save(out/'source-check.json',dict(cache=cache,cache_hit=hit,plan_records=plan['records'],total=plan.get('total'),
              plan_issues=plan.get('issues'),course_issues=raw.get('issues',[]),sheets=raw.get('sheets',{}),
              draft=True,assumed_details=assumed_details))
        (out/'schedule.md').write_text(render(result),encoding='utf8')
        (out/'reply.md').write_text(student_reply(result,previous),encoding='utf8')
        save(out/'result.json',result)
        print(json.dumps(dict(draft=True,semester=term,assumed=len(assumed),cache_hit=hit,selected=len(result['selected']),
                              credits=result['credits'],unresolved=len(result['unresolved']),issues=len(result['notes']),
                              changes={k:len(v) for k,v in result['delta'].items()})))
        return
    pdf,catalog,done,profile,out,*old=args
    cfg=read(profile)
    plan,raw,cache,hit=cached_sources(pdf,catalog,old,out,prepare)
    if hit and done.suffix.lower()=='.xlsx' and prepare:prepare()
    history=transcript(done)
    previous=read(old[0]) if old else None
    if previous:require(previous['semester']==str(cfg['semester']),'跨学期调整')
    for c in raw['courses']:
        for key in ['review','syllabus']:
            text=cfg.get(key,{}).get(c['code'])
            if text:c[key]=text
    result=run(plan,raw,history,cfg,previous)
    save(out/'source-check.json',dict(cache=cache,cache_hit=hit,plan_records=plan['records'],total=plan.get('total'),plan_issues=plan.get('issues'),
          course_issues=raw.get('issues',[]),sheets=raw.get('sheets',{})))
    (out/'schedule.md').write_text(render(result),encoding='utf8')
    (out/'reply.md').write_text(student_reply(result,previous),encoding='utf8')
    save(out/'result.json',result)
    print(json.dumps(dict(cache_hit=hit,selected=len(result['selected']),credits=result['credits'],unresolved=len(result['unresolved']),
                       issues=len(result['notes']),changes={k:len(v) for k,v in result['delta'].items()})))
