import unittest,sys,copy
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'bnu-courses/scripts'))
from planner import run,slots,evidence

def course(code,meetings,category='专业必修课',module='类A'):
    r=dict(code=code,name=code,category=category,module=module,credit=2,windows={'4':{'type':'定向数字'}})
    c=dict(name=code,code=code,credit=2,classes={})
    for i,t in enumerate(meetings):
        key=f'{code}-{i+1:02}'
        c['classes'][key]=dict(code=key,limit=20,meetings=[dict(time=s,teacher='教员') for s in t.split(';')])
    return r,c

class Tests(unittest.TestCase):
    def setUp(self):
        self.plan=dict(total=6,records=[])
        self.src=dict(courses=[])
        self.cfg=dict(semester=4,targets={'类A':4,'类B':2})
        self.done=[]
        self.add('A',['1-8周 三[3-4节];10周 一[7节]','1-16周 二[1节]'])
        self.add('B',['10周 一[7节]'])
        self.add('C',['1-8周 三[3节]'],'专业选修课','类B')
    def add(self,*args):
        r,c=course(*args)
        self.plan['records'].append(r);self.src['courses'].append(c)
    def solve(self,prev=None):return run(self.plan,self.src,self.done,self.cfg,prev)
    def test_backtrack(self):
        a=self.solve()
        self.assertEqual({x['group'] for x in a['selected']},{'A-02','B-01','C-01'})
    def test_week_intersection(self):
        a=slots({'time':'1-16周(单周) 一[2-4节]'})[0]
        b=slots({'time':'1-16周(双周) 一[2-4节]'})[0]
        self.assertTrue(len(a)==len(b)==24 and not a&b)
    def test_unknown(self):
        self.src['courses'][0]['classes']['A-02']['meetings'][0]['time']='未知'
        self.assertEqual(len(self.solve()['unresolved']),1)
    def test_virtual(self):
        self.assertEqual(slots({'time':'1周 一[1节] 网上自学'})[0],set())
    def test_contradiction(self):
        self.done=[dict(code='C',credit=8,status='done',semester=1)]
        a=self.solve(); self.assertEqual(a['ledger']['类B']['done'],0)
        self.assertTrue(any('冲突' in m for m in a['notes']))
    def test_module(self):
        self.plan['records'][2]['windows']['1']={'type':'弹性打勾'}
        self.done=[dict(code='C',credit=2,status='done',semester=1)]*2
        a=self.solve()
        self.assertEqual(a['ledger']['类B']['done'],2)
        self.assertEqual(a['ledger']['类A']['done'],0)
    def test_revise(self):
        a=self.solve()
        self.cfg.update(lock=['B-01'],blocked=['1-16周 三[3节]'])
        b=self.solve(a)
        self.assertEqual(b['delta'],{'removed':['C-01'],'added':[]})
    def test_lock(self):
        self.cfg.update(lock=['A-01','B-01'])
        with self.assertRaises(ValueError):self.solve()
    def test_soft(self):
        self.cfg.update(soft=['1-16周 一[7节]'])
        self.assertTrue(any('软冲突' in str(x['tags']) for x in self.solve()['selected']))
    def test_window(self):
        self.plan['records'][2]['windows']={'5':{'type':'定向数字'}}
        self.assertNotIn('C',[x['code'] for x in self.solve()['selected']])
    def test_content(self):
        self.assertNotIn('大纲·小组',evidence(dict(syllabus='简介：小组。考核方式：无小组。')))
    def test_cross(self):
        self.cfg.update(cross=['C'])
        self.assertEqual(self.solve()['credits'],[4,4])
    def test_pending_required(self):
        self.done=[dict(code='B',credit=99,status='done')]
        self.assertIn('B',self.solve()['unresolved'])
        self.done=[dict(code='B',status='failed')]
        self.assertIn('B',[x['code'] for x in self.solve()['selected']])
    def test_backup_after_failure(self):
        self.add('D',['1-8周 三[3节]'],'专业选修课','类B')
        self.cfg.update(reach=['C'],backup=['D'])
        a=self.solve()
        self.assertEqual(a['alternatives'][0]['replaces'],'C-01')
        self.assertEqual(a['credits'],[4,6])
        self.cfg.update(lock=['C-01'])
        self.assertFalse(self.solve()['alternatives'])
    def test_fallback(self):
        self.cfg.update(reach=['C'])
        self.plan['records'][2]['windows']['5']={'type':'定向数字'}
        self.add('D',['2周 四[1节]'],'专业选修课','类B')
        self.plan['records'][-1]['windows']={'6':{'type':'定向数字'}}
        a=self.solve()
        self.assertEqual(a['credits'],[4,6])
        self.assertEqual([v['code'] for v in next(x for x in a['selected'] if x['code']=='C')['future']],['D'])
if __name__=='__main__':unittest.main()
