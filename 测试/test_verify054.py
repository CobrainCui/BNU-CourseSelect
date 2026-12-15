import json,subprocess,tempfile,sys
from pathlib import Path
root=Path(sys.argv[1]).resolve()
with tempfile.TemporaryDirectory() as tmp:
    f=Path(tmp)/"test.json"
    for status in ["running","partial","full","catalog_only"]:
        n=int(status!="catalog_only")
        data=dict(courses=[dict(code="A",credit=1,name="sample",classes={"A-01":{"meetings":[{"time":"1"}]}} if n else {})],counts=dict(courses=1,classes=n,meetings=n,missing=1-n),result=dict(status=status,message="PRIVATE",extra="PRIVATE"))
        f.write_text(json.dumps(data),encoding="utf8")
        raw=subprocess.check_output(["node",str(root/"scripts/check.cjs"),"verify",str(f)])
        response=json.loads(raw)
        assert b"PRIVATE" not in raw and response["result"]["status"]==status,response
        assert response["status"]==(status if status in ("running","partial") else "passed")
        print(status,"OK")
