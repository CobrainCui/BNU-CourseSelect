"""Workspace-only runtime for dsh's bundled Windows CPython 3.12 x64."""
import hashlib,io,json,sys,zipfile,urllib.request
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

def valid(folder,expected):
    if not folder.is_dir() or folder.is_symlink():return False
    files={}
    for p in folder.rglob('*'):
        if p.is_symlink():return False
        if p.is_file():
            files[p.relative_to(folder).as_posix()]=hashlib.sha256(p.read_bytes()).hexdigest()
    return hashlib.sha256(json.dumps(files,sort_keys=True).encode()).hexdigest()==expected

def fetch(item):
    _,url,digest,size=item
    if not url.startswith('https://files.pythonhosted.org/'):raise ValueError('依赖地址不匹配')
    try:
        with urllib.request.urlopen(url,timeout=40) as r:data=r.read(size+1)
    except OSError as exc:raise RuntimeError('dsh 需要允许从 files.pythonhosted.org 下载依赖，请检查网络或单次授权') from exc
    if len(data)!=size or hashlib.sha256(data).hexdigest()!=digest:raise ValueError('依赖校验失败')
    return data

def prepare(base,features):
    sys.dont_write_bytecode=True
    spec=json.loads(Path(__file__).with_name('dsh.lock').read_text(encoding='utf8'))
    if base.is_symlink() or base.resolve().parent!=Path.cwd().resolve():raise ValueError('工作区缓存位置无效')
    base.mkdir(exist_ok=True)
    for group in sorted(set(features)):
        expected=spec['tree'][group]
        prefix=group+'-'+expected[:16]+'-'
        folder=next((f for f in base.glob(prefix+'*') if valid(f,expected)),None)
        if folder is None:
            items=[x for x in spec['items'] if x[0]==group]
            with ThreadPoolExecutor(max_workers=4) as pool:
                wheels=list(pool.map(fetch,items))
            folder=base/(prefix+uuid4().hex)
            folder.mkdir()
            for data in wheels:
                with zipfile.ZipFile(io.BytesIO(data)) as z:z.extractall(folder)
            if not valid(folder,expected):raise ValueError('解压校验失败')
            print('dsh installed',group,sum(x[3] for x in items),file=sys.stderr)
        sys.path.insert(0,str(folder))
