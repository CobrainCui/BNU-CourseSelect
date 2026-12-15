from pathlib import Path
from zipfile import ZipFile, ZIP_DEFLATED
import sys
root = Path("bnu-courses")
output = Path("交付/bnu-courses-0.5.10.zip")
output.parent.mkdir(exist_ok=True)
vendor = root/"scripts/vendor/playwright-core"
scripts="batch.cjs browser.cjs check.cjs simulate.cjs courses.py pipeline.py planner.py sources.py start.py dsh_runtime.py dsh.lock runtime.lock start.sh start.ps1".split()
files=[root/"SKILL.md",root/"references/SOP.md",root/"references/inputs.md",root/"references/dsh.md",*(root/"scripts"/n for n in scripts)]
required=files+[vendor/n for n in "LICENSE ThirdPartyNotices.txt NOTICE index.js package.json browsers.json lib/bootstrap.js lib/coreBundle.js lib/utilsBundle.js".split()]
for f in required:
    if not f.is_file() or not f.stat().st_size:raise FileNotFoundError(f)
with ZipFile(output, "w", ZIP_DEFLATED, compresslevel=9) as z:
    for f in files:
        z.write(f)
    for f in sorted(vendor.rglob("*")):
        rel=f.relative_to(vendor)
        if rel.parts[:2] in {("lib","vite"),("lib","tools")} or f.name in {"webp_codec.wasm","xdg-open"}:continue
        if not f.is_file() or rel.parts[0] in {"bin","types"}:
            continue
        if rel.parts[0]=="lib" or f.name in {"package.json","index.js","index.mjs","browsers.json","NOTICE","LICENSE","ThirdPartyNotices.txt"}:
            z.write(f)
with ZipFile(output) as z:
    assert all(f.as_posix() in z.namelist() for f in required)
    assert z.testzip() is None
    assert not any(n.endswith(('.html','.txt','.json')) and '/vendor/' not in n for n in z.namelist())
    dest=Path(sys.argv[1])
    dest.mkdir(parents=True,exist_ok=False)
    z.extractall(dest)
    print(output,output.stat().st_size,len(z.namelist()))
