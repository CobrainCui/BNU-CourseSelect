"""User-scoped bootstrap, with no bridge or Agent dependencies."""
import os, sys, subprocess, platform, hashlib, zipfile, shutil, tempfile, urllib.request, json
from pathlib import Path
ROOT=Path(__file__).resolve().parent
HOME=Path.home()
BASE=HOME/'.bnu-courses'/'runtime-v4'
HOSTS=('workbuddy','doubao','dsh','trae','generic')
def architecture():
    if sys.platform=='win32':
        return os.environ.get('PROCESSOR_ARCHITEW6432') or os.environ.get('PROCESSOR_ARCHITECTURE') or platform.machine()
    return platform.machine()

def dsh_session():
    # Another agent may have selected dsh's Python. That is not a host signal.
    keys=[k.upper() for k in os.environ]
    return (sum(k.startswith('DSH_') for k in keys)>=2 and
            not any(k.startswith(('WORKBUDDY_','DOUBAO_','TRAE_')) for k in keys))

def detect():
    if dsh_session():return 'dsh'
    for key in ('workbuddy','doubao','trae'):
        if any(k.upper().startswith(key.upper()+'_') for k in os.environ):return key
    for path in (Path(sys.executable),ROOT):
        parts={part.lower() for part in path.parts}
        for key in ('workbuddy','doubao','trae'):
            if '.'+key in parts:return key
        if 'doubao_cli' in parts:return 'doubao'
    hints=' '.join(os.environ.get(n,'') for n in ['TERM_PROGRAM','VSCODE_GIT_ASKPASS_MAIN']).lower()
    return next((k for k in ('workbuddy','doubao','trae') if k in hints),'generic')

def candidates(host):
    local=Path(os.environ.get('LOCALAPPDATA',HOME/'AppData/Local'))
    binary='node.exe' if os.name=='nt' else 'node'
    patterns={'workbuddy':[(HOME/'.workbuddy/binaries/node/versions','*/'+binary),(HOME/'.workbuddy/binaries/node/versions','*/bin/node')],
       'doubao':[(local/'doubao_cli/sandbox_envs_dir/sandbox_runtime/bases','*/node/'+binary)],
       'dsh':[(HOME/'.dsh/dsh-runtimes/dsh-primary-runtime/dependencies/node',binary),(HOME/'.dsh/dsh-runtimes/dsh-primary-runtime/dependencies/node','bin/node')]}
    for parent,pat in patterns.get(host,[]):
        yield from sorted(parent.glob(pat),reverse=True)
    for directory in os.get_exec_path():
        if not directory or not Path(directory).is_absolute():continue
        yield Path(directory)/binary
    yield BASE/'node22'/binary
def node(host):
    for f in candidates(host):
        if not f.is_file():continue
        try:
            if int(subprocess.check_output([str(f),'-v'],timeout=5,text=True).strip().lstrip('v').split('.')[0])>=20:return f
        except (ValueError,subprocess.SubprocessError,OSError):pass
    key='node-'+{'win32':'win','darwin':'mac'}[sys.platform]+('-arm64' if platform.machine().lower() in ['arm64','aarch64'] else '-x64')
    url,digest=next(line.split()[1:] for line in (ROOT/'runtime.lock').read_text().splitlines() if line.startswith(key+' '))
    target=BASE/'node22'/('node.exe' if os.name=='nt' else 'node')
    target.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(dir=BASE) as tmp:
        path=Path(tmp)/'node.whl'
        with urllib.request.urlopen(url,timeout=60) as source,path.open('wb') as output:
            shutil.copyfileobj(source,output)
        if hashlib.sha256(path.read_bytes()).hexdigest()!=digest:raise ValueError('Node 校验失败')
        with zipfile.ZipFile(path) as z:
            entry=next(x for x in z.namelist() if x.endswith('/'+target.name))
            exe=Path(tmp)/target.name
            exe.write_bytes(z.read(entry));exe.chmod(0o700);exe.replace(target)
    return target

def load_deps(host,features):
    if not features:return
    if host=='dsh' and dsh_session() and sys.platform=='win32' and sys.version_info[:2]==(3,12) and architecture().upper()=='AMD64':
        from dsh_runtime import prepare
        return prepare(Path.cwd()/'.bnu-dsh-runtime',features)
    deps(features)

def deps(features):
    req={'pdf':('pdfplumber==0.11.9','pypdf==6.21.4'),'xlsx':('openpyxl==3.1.5',)}
    todo=[s for k in sorted(set(features)) for s in req[k]]
    if not todo:return
    folder=BASE/(sys.implementation.cache_tag+'-'+architecture()+'-'+hashlib.sha256(str(todo).encode()).hexdigest()[:10])
    def ready(path):
        if not all((path/(s.replace('==','-')+'.dist-info')/'METADATA').is_file() for s in todo):return False
        marker=path/'.ready-v5'
        if marker.is_file():
            try:
                entries=json.loads(marker.read_text(encoding='utf8'))
                if entries and all(Path(k).name==k and (path/k).exists() for k in entries):return True
            except (OSError,ValueError,TypeError):pass
        check=';'.join('import '+s.partition('==')[0] for s in todo)
        if subprocess.run([sys.executable,'-I','-S','-c','import sys;sys.path.insert(0,'+repr(str(path))+');'+check],
            stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL).returncode:return False
        try:marker.write_text(json.dumps([x.name for x in path.iterdir() if not x.name.startswith('.')]),encoding='utf8')
        except OSError:pass
        return True
    if not ready(folder):
        BASE.mkdir(mode=0o700,parents=True,exist_ok=True)
        with tempfile.TemporaryDirectory(dir=BASE) as temp:
            tmp=Path(temp)/'env'
            subprocess.run([sys.executable,'-I','-m','pip','--isolated','install','--disable-pip-version-check',
                '--only-binary=:all:','--timeout','45','--retries','1','--target',str(tmp),'-q',*todo],check=True)
            if not ready(tmp):raise RuntimeError('依赖未通过隔离检查')
            if not ready(folder):
                if folder.exists():
                    import uuid
                    folder.rename(BASE/(folder.name+'.backup-'+uuid.uuid4().hex))
                tmp.rename(folder)
        if not ready(folder):raise RuntimeError('隔离环境不可用')
    sys.path.insert(0,str(folder))

def main(argv):
    global BASE
    host=detect()
    if argv[:1]==['--host']:
        host=argv[1];argv=argv[2:]
    if host not in HOSTS:raise ValueError('host')
    if host=='dsh' and not dsh_session():host=detect()
    BASE=Path.cwd()/'.bnu-dsh-runtime' if host=='dsh' else HOME/'.bnu-courses'/'runtime-v4'
    cmd=argv[0] if argv else 'doctor'
    args=argv[1:]
    if cmd in ['check','browser']:
        return subprocess.call([str(node(host)),str(ROOT/(cmd+'.cjs')),*args])
    if cmd=='doctor':
        print(json.dumps(dict(host=host,os=sys.platform,python=platform.python_version(),node=any(x.is_file() for x in candidates(host)),bridge_required=False)))
        return 0
    if cmd=='setup':
        if 'node' in args:node(host)
        load_deps(host,[s for s in args if s!='node'])
        print('ready',host,*args);return 0
    if cmd=='replay':return subprocess.call([sys.executable,str(ROOT/'courses.py'),*args])
    if cmd=='draft':
        import argparse
        p=argparse.ArgumentParser(prog='start.py draft')
        p.add_argument('pdf');p.add_argument('catalog');p.add_argument('out')
        grp=p.add_mutually_exclusive_group(required=True)
        grp.add_argument('--history');grp.add_argument('--assume-through',type=int)
        p.add_argument('--semester',type=int);p.add_argument('--max-credits',type=float);p.add_argument('--old')
        for k in ('blocked','soft','dislike','avoid-tags','prefer','reach','backup','exclude','lock','unlock','unblock'):
            p.add_argument('--'+k,action='append',default=[])
        opts=vars(p.parse_args(args))
        for k in ('pdf','catalog','out','history','old'):
            if opts.get(k) is not None:
                if k=='old' and not str(opts[k]).strip():raise ValueError('缺少 --old 参数')
                opts[k]=Path(opts[k]).resolve()
        if opts.get('old') and not opts['old'].is_file():raise FileNotFoundError(opts['old'])
        features=[]
        if opts['pdf'].suffix.lower()=='.pdf':features.append('pdf')
        if opts['catalog'].suffix.lower()=='.xlsx' or (opts.get('history') and opts['history'].suffix.lower()=='.xlsx'):features.append('xlsx')
        from pipeline import execute
        execute('draft',opts,lambda:load_deps(host,features))
        return 0
    if cmd not in ['plan','extract','import']:raise ValueError('command')
    old_arg=None
    pos=[]
    i=0
    while i<len(args):
        v=args[i]
        if cmd=='plan' and (v=='--old' or v.startswith('--old=')):
            if old_arg is not None:raise ValueError('重复 --old 参数')
            if v=='--old':
                if i+1>=len(args) or not args[i+1].strip() or args[i+1].startswith('-'):raise ValueError('缺少 --old 参数')
                old_arg=args[i+1];i+=2
            else:
                val=v.split('=',1)[1]
                if not val.strip():raise ValueError('缺少 --old 参数')
                old_arg=val;i+=1
            continue
        if v.startswith('-'):raise ValueError('未知参数: '+v)
        pos.append(v);i+=1
    if cmd=='plan':
        if old_arg is not None:
            if len(pos)!=5:raise ValueError('plan 需要 5 个位置参数（与可选 --old）')
            pos.append(old_arg)
        elif len(pos) not in (5,6):raise ValueError('plan 需要 5 或 6 个参数')
    elif cmd=='extract' and len(pos) not in (2,3):raise ValueError('extract 需要 2 或 3 个参数')
    elif cmd=='import' and len(pos)!=2:raise ValueError('import 需要 2 个参数')
    args=[Path(v).resolve() for v in pos]
    if cmd=='plan' and len(args)==6 and not args[5].is_file():raise FileNotFoundError(args[5])
    features=[]
    if cmd in ['plan','extract'] and args[0].suffix.lower()=='.pdf':features.append('pdf')
    if any(v.suffix.lower()=='.xlsx' for v in args):features.append('xlsx')
    from pipeline import execute
    if cmd!='plan':load_deps(host,features)
    execute(cmd,args,lambda:load_deps(host,features))
    return 0

if __name__=='__main__':
    try:sys.exit(main(sys.argv[1:]))
    except OSError as e:
        import traceback
        frame=traceback.extract_tb(e.__traceback__)[-1]
        print('STOP',type(e).__name__,e.errno,getattr(e,'winerror',None),Path(frame.filename).name,frame.lineno,
              '使用本人可写的新目录，核对文件路径，勿修改权限',file=sys.stderr)
        sys.exit(1)
    except Exception as e:
        print('STOP',type(e).__name__,str(e)[:110] if type(e) in (ValueError,RuntimeError) else '请检查文件、依赖及输出目录',file=sys.stderr)
        sys.exit(1)
