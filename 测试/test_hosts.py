from pathlib import Path
from unittest.mock import patch
import sys,tempfile,os,json
sys.path.insert(0,str(Path(sys.argv[1]).resolve()/'scripts'))
import start,dsh_runtime
from contextlib import redirect_stdout
import io
with tempfile.TemporaryDirectory() as d:
    cwd=Path.cwd()
    os.chdir(d)
    try:
        with patch.dict(os.environ,{},clear=True),patch.object(start,'ROOT',Path(d)/'dsh-demo'/'scripts'),patch.object(sys,'executable',str(Path(d)/'python.exe')):
            assert start.detect()=='generic'
            for host in ('trae','workbuddy','doubao'):
                with patch.dict(os.environ,{host.upper()+'_TEST':'1'}):assert start.detect()==host
            with patch.object(sys,'executable',str(Path(d)/'.dsh'/'dsh-runtimes'/'python.exe')):
                assert start.detect()=='generic'
                with patch.dict(os.environ,{'DSH_ONE':'1','DSH_TWO':'1'}):
                    assert start.detect()=='dsh'
                    with patch.dict(os.environ,{'DOUBAO_TEST':'1'}):assert start.detect()=='doubao'
        with patch.object(dsh_runtime,'prepare',side_effect=AssertionError('unexpected dsh download')),patch.object(start,'deps') as normal:
            for host in ('workbuddy','trae','doubao','generic'):
                start.main(['--host',host,'setup','pdf','xlsx'])
            assert normal.call_count==4 and not (Path(d)/'.bnu-dsh-runtime').exists()
            start.load_deps('dsh',[])
        with patch.object(sys,'platform','win32'),patch.object(sys,'version_info',(3,12)),patch.object(start,'architecture',return_value='AMD64'),patch.object(start,'dsh_session',return_value=True),patch.object(dsh_runtime,'prepare') as custom:
            start.load_deps('dsh',['xlsx'])
            custom.assert_called_once_with(Path.cwd()/'.bnu-dsh-runtime',['xlsx'])
        with patch.object(dsh_runtime.urllib.request,'urlopen',return_value=io.BytesIO(b'bad')):
            try:dsh_runtime.fetch(['pdf','https://files.pythonhosted.org/fixture','wrong',3])
            except ValueError:pass
            else:raise AssertionError('checksum mismatch ignored')
    finally:os.chdir(cwd)
print('host isolation OK')
