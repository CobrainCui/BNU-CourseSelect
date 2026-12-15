"""Run from workspace root against an extracted release, with no school connection."""
from pathlib import Path
import sys,tempfile,json
sys.path.insert(0,str(Path(sys.argv[1]).resolve()/'scripts'))
import pipeline as m
calls=[]
def parse(pdf,out):
    calls.append(1)
    return dict(records=[],issues=[],total=1,clause_pages={'1':'private'})
m.curriculum=parse
m.workbook=lambda x:dict(courses=[])
with tempfile.TemporaryDirectory() as tmp:
    root=Path(tmp)
    p=root/'a.pdf'; c=root/'a.xlsx'
    p.write_bytes(b'abc'); c.write_bytes(b'xyz')
    def step(i,hit):
        folder=root/str(i)
        plan,raw,info,actual=m.cached_sources(p,c,[root/str(i-1)/'result.json'] if i else [],folder,None)
        assert actual==hit and raw=={'courses':[]} and plan['total']==1
        m.save(folder/'source-check.json',dict(cache=info))
        if hit:assert 'clause_pages' not in plan
        return folder/'inputs.json.gz'
    step(0,False)
    step(1,True).write_bytes(b'bad')
    step(2,False)
    c.write_bytes(b'xyc')
    step(3,False)
    p.write_bytes(b'abd')
    step(4,False)
    step(5,True)
    (root/'5/source-check.json').write_bytes(b'?')
    step(6,False)
    assert len(calls)==5
    try:step(6,False)
    except FileExistsError:pass
    else:raise AssertionError('overwrote directory')
    print('cache checks OK')
