"""Local source adapters. Extract evidence without inferring recognition rules."""
import re, csv, json
from pathlib import Path
from courses import snapshot, require, read, save

def compact(v):
    return re.sub(r'\s+', '', str(v or ''))

def slices(img, out, page, spec):
    from PIL import Image, ImageDraw
    # Fractions of page dimensions, supplied after locating headers and row boundaries.
    y, end, rows = spec['body_top'], spec['body_end'], spec['rows']
    x = spec['boundaries']
    require(0 <= spec['header_top'] < y < end <= 1 and 1 <= rows <= 500 and
            len(x)==9 and sorted(set(x))==x and 0<=x[0]<x[-1]<=1,'缺少有效切片坐标')
    w,h=img.size
    head=img.crop((0,int(h*spec['header_top']),w,int(h*y)))
    for i in range(0,rows,9):
        top=lambda k:int(h*(y+(end-y)*min(k,rows)/rows))
        body=img.crop((0,top(i),w,top(i+9)))
        part=Image.new('RGB',(w,head.height+body.height),'white')
        part.paste(head);part.paste(body,(0,head.height))
        for boundary in x:
            ImageDraw.Draw(part).line((int(w*boundary),0,int(w*boundary),part.height),fill='#94bad4',width=2)
        part.save(out/f'p{page}-{i+1}.png')

def curriculum(file,out,scan=None):
    import pdfplumber,pypdf
    clauses=[p.extract_text() or '' for p in pypdf.PdfReader(file).pages]
    records=[]; issues=[]; layout=None; major=module=''; prev=0
    with pdfplumber.open(file) as pdf:
        for number,page in enumerate(pdf.pages,1):
            if not page.objects and not page.chars:continue
            if str(number) in (scan or {}) or not page.chars:
                img=page.to_image(resolution=200).original
                if str(number) in (scan or {}): slices(img,out,number,scan[str(number)])
                else: img.thumbnail((850,1200)); img.save(out/f'p{number}-定位.png')
                issues.append(f'p{number} 扫描表待逐片核对')
                continue
            for t in page.find_tables():
                if len(t.columns)<11: continue
                table=t.extract(); first=0
                def cells(idx):
                    return [(box[0],box[2],compact(txt)) for box,txt in zip(t.rows[idx].cells,table[idx]) if box]
                head=next((i for i in range(min(6,len(table))) if '课程名称' in map(compact,table[i])),None)
                if head is not None:
                    layout=None;major=module=''
                    fields={txt:(a,b) for a,b,txt in cells(head)}
                    codebox=fields.get('课程编号') or fields.get('课程代码')
                    for j in range(head,min(len(table),head+5)):
                        sem=[(a,b,v) for a,b,v in cells(j) if v in list('12345678')]
                        if [x[2] for x in sem]==list('12345678') and codebox and '学分' in fields:
                            layout=(codebox,fields['课程名称'],fields['学分'],sem)
                            first=j+1;break
                elif prev!=number-1: layout=None
                if not layout:
                    issues.append(f'p{number} 表头不完整，需坐标复核');continue
                prev=number
                for j in range(first,len(table)):
                    cells0=cells(j)
                    def at(box):
                        return ''.join(v for a,b,v in cells0 if box[0]-1<=(a+b)/2<box[1]+1)
                    code,name,credit=map(at,layout[:3])
                    cats=[compact(x) for x in table[j][:2]]
                    if cats[0] and cats[0]!=major:major=cats[0];module=''
                    if cats[1]:module=cats[1]
                    if records and records[-1]['code'].endswith('-') and code and not name and not credit:
                        records[-1]['code']+=code;continue
                    if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9/_-]{3,}',code) or not name or not re.fullmatch(r'\d+(\.\d+)?',credit):
                        if name and (credit or code) and '小计' not in major:issues.append(f'p{number} 行{j+1} 编号或学分待核实')
                        continue
                    windows={}
                    for a,b,s in layout[3]:
                        v=at((a,b))
                        if not v: continue
                        kind='弹性打勾' if v in ('√','✓','✔') else '定向数字' if re.fullmatch(r'\d+(\.\d+)?(\+\d+)*',v) else '待核实'
                        windows[s]={'type':kind,'value':v}
                    if not windows or any(x['type']=='待核实' for x in windows.values()):issues.append(f'p{number} {code} 学期待核实')
                    records.append(dict(code=code,name=name,credit=float(credit),category=major,module=module or major,
                                        windows=windows,page=number,row=j+1))
    text='\n'.join(clauses)
    totals=sorted(set(re.findall(r'毕业总学分[：:]\s*(\d+(?:\.\d+)?)',text)))
    if len(totals)!=1:issues.append('毕业总分待核实')
    return dict(records=records,total=float(totals[0]) if len(totals)==1 else None,issues=issues,
                clause_pages={str(i+1):v for i,v in enumerate(clauses)})

def rows(file):
    if file.suffix.lower()=='.csv':
        with file.open(encoding='utf-8-sig',newline='') as f: yield 'csv',list(csv.DictReader(f))
    else:
        import openpyxl
        book=openpyxl.load_workbook(file,read_only=True,data_only=True,keep_links=False)
        try:
            for sheet in book:
                values=sheet.values
                keys=[str(x or '').strip() for x in next(values,())]
                yield sheet.title,[dict(zip(keys,row)) for row in values if any(v is not None for v in row)]
        finally:book.close()

def get(row,*keys):
    return next((str(row[k]).strip() for k in keys if row.get(k) is not None and str(row[k]).strip()),'')

def workbook(file):
    courses={}; sheets={}; warnings=[]; syllabi={}; idmap={}
    sheet_gaps=set()
    for title,table in rows(file):
        sheets[title]=len(table)
        hdr_keys=set(table[0]) if table else set()
        col_weeks=bool(hdr_keys & {'week_list','weeks','上课周次'})
        col_day=bool(hdr_keys & {'day_of_week','星期'})
        col_periods=bool(hdr_keys & {'period_list','periods','节次'})
        for r in table:
            code=get(r,'course_code','课程代码','课程编号')
            if not code:continue
            if '大纲全文' in r:
                syllabi[code]=get(r,'大纲全文');continue
            if not any(k in r for k in ['class_no','上课班号','course_name','课程名称']):continue
            name=get(r,'course_name','课程名称')
            c=courses.setdefault(code,dict(code=code,classes={},name=name))
            if not c['name']:c['name']=name
            require(not name or name==c['name'],'同号异名，需区分计划')
            for key,names in {'credit':['credit','学分'],'assessment':['exam_type','考核方式'],
                'category':['category_raw','课程类别'],'nature':['nature','课程性质'],
                'campus':['campus','校区'],'syllabus_url':['syllabus_url','教学大纲链接']}.items():
                v=get(r,*names)
                if v:
                    if key=='credit':
                        v=float(v);require(c.get(key,v)==v,'学分冲突')
                    c[key]=v
            no=get(r,'class_no','上课班号')
            if not no:continue
            k=get(r,'class_code','上课班级代码') or code+'-'+no
            ident=get(r,'class_id','教学班ID')
            if ident:require(idmap.setdefault(k,ident)==ident,'班号冲突')
            g=c['classes'].setdefault(k,dict(code=k,limit=get(r,'enroll_limit','限选人数'),
                label=get(r,'class_name','上课班级名称'),meetings=[]))
            m=dict(time=get(r,'schedule_text','上课时间地点','week_period_text','周次节次'),
                teacher=get(r,'teacher','教师'),form=get(r,'teaching_form','授课形式'),
                weeks=get(r,'week_list','weeks','上课周次'),weekday=get(r,'day_of_week','星期'),
                periods=get(r,'period_list','periods','节次'))
            if m not in g['meetings']:g['meetings'].append(m)
            if col_weeks and not m['weeks']:sheet_gaps.add((k,'weeks'))
            unsched=any(tag in m['time'] for tag in ('不排时间',)) or '自学' in (m['form']+m['time'])
            if not unsched:
                if col_day and not m['weekday']:sheet_gaps.add((k,'weekday'))
                if col_periods and not m['periods']:sheet_gaps.add((k,'periods'))
    require(courses,'未识别课程表列名')
    for c in courses.values():
        if c['code'] in syllabi:c['syllabus']=syllabi[c['code']]
        for k in ['credit','syllabus']:
            if not c.get(k):warnings.append([c['code'],k])
        for g in c['classes'].values():
            if not g['meetings']:
                warnings.append([g['code'],'time'])
                continue
            for k in ['teacher','time']:
                if any(not m[k] for m in g['meetings']):warnings.append([g['code'],k])
    for code,field in sorted(sheet_gaps):
        if [code,field] not in warnings:warnings.append([code,field])
    result=snapshot(list(courses.values()),'workbook')
    result.update(sheets=sheets,issues=warnings)
    return result

def transcript(file):
    if file.suffix=='.json':return read(file)
    result=[]
    for _,table in rows(file):
        for r in table:
            code=get(r,'code','课程代码','课程编号')
            if not code:continue
            status=get(r,'status','状态')
            line=dict(code=code,status={'已修':'done','在修':'taking'}.get(status,status))
            for key,label in [('semester','学期'),('credit','学分'),('name','课程名称')]:
                if get(r,key,label):line[key]=get(r,key,label)
            result.append(line)
    require(result,'未识别已修记录')
    return result
