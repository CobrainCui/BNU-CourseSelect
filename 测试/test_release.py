import tempfile,sys,subprocess,shutil,zipfile
from pathlib import Path
from unittest.mock import patch
root=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(root/'bnu-courses/scripts'))
import start
real=subprocess.run
def fakepip(args,**kwargs):
    if 'pip' not in args:return real(args,**kwargs)
    dst=Path(args[args.index('--target')+1])
    (dst/'openpyxl-3.1.5.dist-info').mkdir(parents=True)
    (dst/'openpyxl-3.1.5.dist-info/METADATA').write_text('Version: 3.1.5')
    (dst/'openpyxl.py').write_text('import fixture_dependency')
    (dst/'fixture_dependency.py').write_text('pass')
with tempfile.TemporaryDirectory() as t:
    base=Path(t)
    start.BASE=base/'runtime'
    with patch.object(subprocess,'run',fakepip):
        start.deps(['xlsx'])
        folder=Path(sys.path.pop(0))
        assert (folder/'.ready-v5').is_file()
        (folder/'fixture_dependency.py').rename(folder/'missing.py')
        start.deps(['xlsx'])
        assert Path(sys.path.pop(0))==folder
        assert (folder/'fixture_dependency.py').is_file()
        assert len(list(start.BASE.glob('*.backup-*')))==1
    shutil.copytree(root/'bnu-courses',base/'bnu-courses')
    scripts=base/'bnu-courses/scripts'
    (scripts/'extra.py').write_text('private')
    real([sys.executable,'-X','utf8',root/'pack.py','out'],cwd=base,check=True)
    with zipfile.ZipFile(next((base/'交付').glob('*.zip'))) as z:assert not any(n.endswith('extra.py') for n in z.namelist())
    (scripts/'runtime.lock').rename(scripts/'missing.lock')
    assert real([sys.executable,'-X','utf8',root/'pack.py','out2'],cwd=base,stderr=subprocess.PIPE).returncode!=0
print('repair and packaging OK')
