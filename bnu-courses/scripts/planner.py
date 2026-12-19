"""Deterministic semester planning; inputs are local data, never executable rules."""
import re, json
from collections import defaultdict
from pathlib import Path
from courses import require, read, save
from sources import compact, transcript, workbook, curriculum

DAYS='一二三四五六日'
LEVELS=['保底必选','冲刺热门','稳妥平替','顺手捡漏','待开放跨选']
def numbers(v):
    out=set()
    for part in re.split('[,，、]',str(v)):
        a,_,b=part.partition('-')
        if not a.isdecimal() or b and not b.isdecimal():raise ValueError('区间格式')
        lo,hi=int(a),int(b or a)
        require(1<=lo<=hi<=60,'时间区间越界')
        out.update(range(lo,hi+1))
    return out

def slots(m):
    t=compact(m.get('time',''))
    if any(v in t+compact(m.get('form')) for v in ['网上自学','在线教学','不排时间','异步网课']):
        return set(),'线上或不排时间·另核同步要求'
    try:
        if m.get('weekday') and m.get('periods') and m.get('weeks'):
            d=str(m['weekday']).replace('周','').replace('星期','').replace('天','日')
            day=DAYS.index(d)+1 if d in DAYS and len(d)==1 else int(d)
            require(1<=day<=7,'星期')
            ws=numbers(str(m['weeks']).replace('周',''))
            ps=numbers(str(m['periods']).replace('节',''))
        else:
            if len(re.findall('节[】\\]]',t))>1:return set(),'时间待核实'
            hit=re.search(r'^([\d,，、\-]+)周(?:\(?([单双])周?\)?)?(?:星期|周)?([一二三四五六日天])[\[【]([\d,，、\-]+)节[\]】]',t.replace('（','(').replace('）',')'))
            if not hit:return set(),'时间待核实'
            w,par,d,p=hit.groups()
            ws=numbers(w);ps=numbers(p);day=DAYS.index(d.replace('天','日'))+1
            if par:ws={n for n in ws if n%2==int(par=='单')}
        require(ws and ps,'时间缺失')
        return {(w,day,p) for w in ws for p in ps},('早八' if 1 in ps else '')
    except (ValueError,TypeError):return set(),'时间待核实'

def evidence(c):
    tags=[]
    if c.get('assessment'):tags.append('教务·'+str(c['assessment']))
    for field,prefix in [('syllabus','大纲'),('review','往届')]:
        s=str(c.get(field) or '')
        if field=='syllabus':
            h=re.search(r'考核方式|考核评定|评分标准|成绩评定|考核与评价|课程考核',s)
            s=s[h.start():h.start()+550] if h else ''
        for line in re.split('[。；;\\n]',s):
            for word in ['小组','个人作业','展示','汇报','开卷','闭卷','慕课','线上','点名']:
                if word in line and not re.search(r'无|不|免|取消',line):tags.append(prefix+'·'+word)
            for v in re.findall(r'(?:出勤|考勤)[^。；\d]{0,8}\d+[%％]',line):tags.append(prefix+'·'+v)
    return list(dict.fromkeys(tags))

def expand(plan,profile):
    # Only expand ranges with explicit per-course recognition rules.
    result={}
    for row in plan['records']:
        variants=profile.get('split',{}).get(row['code'])
        if variants is None:variants=[{'code':row['code']}]
        for v in variants:
            item={**row,**v}
            if 'semester' in v:
                k=str(v['semester']);item['windows']={k:row['windows'][k]}
            require(item['code'] not in result,'培养方案重复代码，先确认')
            result[item['code']]=item
    return result

def audit(plan,profile,history):
    rules=expand(plan,profile)
    targets=profile['targets'];term=int(profile['semester'])
    notes=list(plan.get('issues',[]))+list(profile.get('uncertainties',[]))
    ledger={m:dict(target=None if v is None else float(v),done=0,taking=0,target_known=(v is not None)) for m,v in targets.items()}
    warnings=[]
    if profile.get('draft') or any(not b['target_known'] for b in ledger.values()):
        notes.append('草案未核定完整模块学分下限，不作毕业总学分核算')
    elif plan.get('total') is None or abs(sum(targets.values())-plan['total'])>.0001:warnings.append('毕业总分与模块合计未闭合')
    for name,group in profile.get('subtotals',{}).items():
        values=[targets.get(m) for m in group['modules']]
        if None in values or sum(values)!=group['total']:warnings.append(name+'小计矛盾或缺项')
    notes.extend(warnings)
    seen=set();done=set();pending=set()
    for h in history:
        k=h['code'];r=rules.get(k)
        if k in seen:notes.append(k+' 重复记录，不重复抵扣');continue
        seen.add(k)
        if h['status'] in ('failed','withdrawn','退课','未通过','挂科'):
            notes.append(k+' 未取得学分，复核是否需要重修');continue
        pending.add(k)
        if not r or r['module'] not in ledger or h['status'] not in ('done','taking'):
            notes.append(k+' 方案外或认定待核实');continue
        if (h.get('credit') is not None and float(h['credit'])!=r['credit'] or
            h.get('name') and compact(h['name'])!=compact(r['name'])):
            notes.append(k+' 名称或学分冲突，暂不抵扣');continue
        if h.get('semester') and (str(h['semester']) not in r['windows'] or int(h['semester'])>term or
          (h['status']=='done' and int(h['semester'])>=term)):
            notes.append(k+' 学期偏移，待核实');continue
        ledger[r['module']][h['status']]+=r['credit'];done.add(k);pending.discard(k)
    assumed=set(profile.get('assumed',[]))-seen
    for m,b in ledger.items():
        if b['target'] is None:
            b['gap']=None;b['remaining_confirmed']=None
        else:
            b['gap']=max(0,b['target']-b['done']-b['taking'])
            b['remaining_confirmed']=max(0,b['target']-b['done'])
    for k,r in rules.items():
        if k not in seen and k not in assumed and '必修' in r['category'] and r['windows'] and max(map(int,r['windows']))<term:
            notes.append(k+' 早期方案项目无记录，待核实')
    if assumed:
        through=profile.get('assume_through')
        notes.append(f'假设第1–{through}学期基础必修已修（{len(assumed)}门，仅防重排，未核销真实学分）' if through else f'含{len(assumed)}门假设已修课程（仅防重排，未核销真实学分）')
    return rules,ledger,done,pending,notes,warnings

def run(plan,raw,history,cfg,previous=None):
    rules,ledger,seen,pending,notes,warnings=audit(plan,cfg,history)
    assumed=set(cfg.get('assumed',[]))-seen
    term=str(cfg['semester'])
    locked=set(cfg.get('lock',(previous or {}).get('locked',[]))); rejected=set(cfg.get('exclude',[]))
    hard=set();soft=[]
    for name in ['blocked','soft']:
        for t in cfg.get(name,[]):
            s,tag=slots({'time':t})
            require(s and tag!='时间待核实','不可解析的时间约束')
            if name=='blocked':hard.update(s)
            else:soft.append((s,t))
    classes={};pool=defaultdict(list);rejects=defaultdict(list)
    missing=raw.get('missing',[])
    if missing:notes.append(f'{len(missing)} 门无教学班详情，不能推断停开')
    required=set(cfg.get('required',[]))
    required.update(k for k,r in rules.items() if '必修' in r['category'] and r['windows'].get(term,{}).get('type')=='定向数字')
    required-=seen|assumed
    cross=cfg.get('cross',[])
    for code in cross:
        if code not in seen:notes.append(code+' 跨选待开放，学分不计入')
    for c in raw['courses']:
        code=c['code'];r=rules.get(code)
        if code in seen or code in assumed or code in pending or code in rejected or code in cross:continue
        if not r or r['module'] not in ledger:continue
        mod=r['module']
        if term not in r['windows'] or r['windows'][term]['type']=='待核实':continue
        if c.get('credit')!=r['credit'] or compact(c.get('name'))!=compact(r['name']):
            notes.append(code+' 方案与开课信息不一致');continue
        if mod in cfg.get('approval_modules',[]) and code not in cfg.get('approved',[]):
            notes.append(code+' 需导师或前置审批');continue
        if code not in required and ledger[mod]['gap'] is not None and ledger[mod]['gap']<=0:continue
        tags=evidence(c)
        if not c.get('syllabus'):tags.append('大纲待核实')
        for g in c['classes'].values():
            key=g['code']
            if key in rejected:continue
            busy=set();labels=tags.copy();times=[];teachers=[]
            for m in g['meetings']:
                s,label=slots(m);busy|=s
                if label:labels.append(label)
                times.append(m.get('time') or '时间待核实')
                teachers.append(m.get('teacher') or '教师待核实')
                if m.get('form'):labels.append(m['form'])
            for s,t in soft:
                if s&busy:labels.append('软冲突·'+t)
            if not times or '时间待核实' in labels or busy&hard or any(t in a for t in cfg.get('avoid_tags',[]) for a in labels):
                rejects[code].append([key,'时间缺失' if not times or '时间待核实' in labels else '硬约束或偏好',times]);continue
            require(key not in classes,'重复班号')
            level=0 if code in required else 1 if code in cfg.get('reach',[]) else 2 if code in cfg.get('backup',[]) else 3
            item=dict(code=code,group=key,module=mod,name=c['name'],credit=r['credit'],level=LEVELS[level],
                      tags=list(dict.fromkeys(labels)),teachers=list(dict.fromkeys(teachers)),times=times,
                      limit=g.get('limit') or '待核实',label=g.get('label') or '',window=r['windows'][term]['type'],
                      slots=sorted(busy),virtual=[t for t in times if any(x in t for x in ['不排时间','网上自学','在线教学'])])
            classes[key]=item;pool[code].append(key)
    prev={x['group'] for x in (previous or {}).get('selected',[])}
    pinned=[];occupied=hard.copy()
    for key in sorted(locked):
        require(key in classes,'锁定班级与新条件冲突或缺数据，保留旧版 '+key)
        x=classes[key];s=set(x['slots'])
        require(not occupied&s and all(classes[o]['code']!=x['code'] for o in pinned),'锁定班次彼此冲突')
        pinned.append(key);occupied|=s
    def rank(key):
        x=classes[key]
        return (key not in prev,sum(a.startswith('软冲突') for a in x['tags']),
                sum(t in a for t in cfg.get('dislike',[]) for a in x['tags']),key)
    def options(code,busy):
        return [k for k in sorted(pool[code],key=rank) if not busy.intersection(classes[k]['slots'])]
    todo=sorted(required-{classes[k]['code'] for k in pinned},key=lambda c:(len(pool[c]),c))
    # Search alternatives before declaring a required course impossible.
    best=[];steps=0
    def search(i,taken,busy):
        nonlocal best,steps
        steps+=1
        if len(taken)>len(best):best=taken
        if steps>20000 or i==len(todo) or len(taken)+len(todo)-i<=len(best):return
        for key in options(todo[i],busy):
            search(i+1,taken+[key],busy.union(classes[key]['slots']))
            if len(best)==len(todo) or steps>20000:return
        search(i+1,taken,busy)
    search(0,[],occupied)
    if steps>20000:notes.append('搜索达到上限，未确定最优解')
    chosen=pinned+best
    for k in best:occupied.update(classes[k]['slots'])
    def selected():return [classes[k] for k in chosen]
    def credits():return sum(x['credit'] for x in selected())
    def gap(m):
        g=ledger[m]['gap']
        return None if g is None else g-sum(x['credit'] for x in selected() if x['module']==m)
    unresolved=sorted(required-{x['code'] for x in selected()})
    for code in unresolved:notes.append(code+' 必选未排入，检查全部班次、红线及缺失项')
    limit=cfg.get('max_credits',cfg.get('guide',[0,18 if cfg.get('draft') else 20])[-1])
    if credits()>limit:
        warnings.append('锁定或必修超过负荷上限')
        notes.append(warnings[-1])
    prefer=cfg.get('prefer',[])
    dislike=cfg.get('dislike',[])
    def dislike_min(code):
        return min(sum(t in a for t in dislike for a in classes[g]['tags']) for g in pool[code]) if dislike else 0
    order=sorted((k for k in pool if pool[k] and k not in required),key=lambda k:(
        not any(g in prev for g in pool[k]),prefer.index(k) if k in prefer else len(prefer),
        k in cfg.get('backup',[]),
        rules[k]['windows'].get(term,{}).get('type')!='定向数字' if cfg.get('draft') else False,
        dislike_min(k),
        -len(pool[k]),k))
    alternatives=[]
    for code in order:
        if any(x['code']==code for x in selected()):continue
        opts=options(code,occupied)
        if code in cfg.get('backup',[]):
            alternatives.append(code);continue
        if not opts:continue
        x=classes[opts[0]]
        gval=gap(x['module'])
        if (gval is not None and gval<=0) or credits()+x['credit']>limit:continue
        chosen.append(opts[0]);occupied.update(x['slots'])
    schedule=sorted(selected(),key=lambda x:(LEVELS.index(x['level']),x['code']))
    possible=[]
    for code in alternatives:
        for target in schedule:
            if target['level']!='冲刺热门' or target['group'] in locked or target['module']!=rules[code]['module']:continue
            opts=options(code,occupied.difference(target['slots']))
            if not opts:continue
            x=classes[opts[0]]
            if credits()-target['credit']+x['credit']>limit:continue
            possible.append(dict(x,replaces=target['group'],level='稳妥平替'))
            break
    for x in schedule:
        if x['level']=='冲刺热门':
            x['future']=[dict(code=k,name=r['name'],semester=s,credit=r['credit']) for k,r in rules.items()
               if r['module']==x['module'] and k not in seen and k not in {y['code'] for y in schedule}
               for s,w in r['windows'].items() if int(s)>int(term) and w['type']=='定向数字']
    deferred=[]
    for m,b in ledger.items():
        b['planned']=sum(x['credit'] for x in schedule if x['module']==m)
        if b['gap'] is None:
            b['future_gap']=None
        else:
            b['future_gap']=max(0,b['gap']-b['planned'])
            if b['future_gap'] and not b['planned']:deferred.append(m)
    if deferred:notes.append('本期未排模块见核账表，可查看后续窗口或放宽软偏好')
    high=credits();low=sum(x['credit'] for x in schedule if x['level']!='冲刺热门')
    if cfg.get('guide') and low<cfg['guide'][0]:notes.append('冲刺落空后低于指导下限')
    if any(not x['slots'] for x in schedule):notes.append('虚拟或无固定时段需另核同步要求')
    if any('教师待核实' in x['teachers'] or x['limit']=='待核实' for x in schedule):notes.append('部分教师或名额待核实')
    if high and not cfg.get('rules_confirmed'):notes.append('培养规则尚未确认，当前为草案')
    return dict(ledger=ledger,notes=notes,audit_warnings=warnings,unresolved=unresolved,pending_history=sorted(pending),
      assumed=sorted(assumed),assumed_through=cfg.get('assume_through'),draft=bool(cfg.get('draft')),
      rules_confirmed=bool(cfg.get('rules_confirmed')),
      selected=schedule,alternatives=possible,cross=cross,rejected=rejects,blocked=cfg.get('blocked',[]),
      guide=cfg.get('guide'),delta={'removed':sorted(prev-set(chosen)),'added':sorted(set(chosen)-prev)},
      credits=[low,high],term=raw.get('term'),semester=term,coverage=raw.get('counts'),locked=sorted(locked))
