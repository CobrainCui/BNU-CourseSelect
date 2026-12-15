$ErrorActionPreference='Stop'
$callArgs=@($args)
$hostName='generic'
if($callArgs[0] -eq '--host'){$hostName=$callArgs[1]}
elseif($PSScriptRoot -match '[\\/]\.(workbuddy|trae|doubao|dsh)[\\/]'){$hostName=$Matches[1]}
$candidates=@()
if($hostName -eq 'workbuddy'){$candidates+= "$HOME\.workbuddy\binaries\python\envs\default\Scripts\python.exe"}
if($hostName -eq 'dsh'){$candidates+="$HOME\.dsh\dsh-runtimes\dsh-primary-runtime\dependencies\python\python.exe"}
if($hostName -eq 'doubao'){$candidates+=@(Get-ChildItem "$env:LOCALAPPDATA\doubao_cli\sandbox_envs_dir\sandbox_runtime\bases\*\python\python.exe" -ErrorAction SilentlyContinue | Sort-Object LastWriteTime -Descending | ForEach-Object FullName)}
$base=Join-Path $HOME '.bnu-courses\runtime-v4'
$candidates+="$base\py\Scripts\python.exe"
$candidates+=@(Get-Command python.exe -All -ErrorAction SilentlyContinue | ForEach-Object Source)
$runner=$null
foreach($exe in $candidates){
 if(!(Test-Path -LiteralPath $exe)){continue}
 if($exe -like '*\WindowsApps\python.exe' -and !(Get-ChildItem "$env:LOCALAPPDATA\Microsoft\WindowsApps\PythonSoftwareFoundation.Python.*\python.exe" -ErrorAction SilentlyContinue)){continue}
 & $exe -I -c 'import sys,pip;sys.exit(not ((3,10)<=sys.version_info[:2]<=(3,14)))'
 if($LASTEXITCODE -eq 0){$runner=$exe;break}
}
if(!$runner){
 $arch=if($env:PROCESSOR_ARCHITECTURE -eq 'ARM64'){'arm64'}else{'x64'}
 $key="uv-win-$arch"
 $line=Get-Content "$PSScriptRoot\runtime.lock" | Where-Object {$_.StartsWith("$key ")}
 $id,$url,$sha=$line.Split(' ')
 $tmp=Join-Path $base ([guid]::NewGuid().ToString())
 New-Item -ItemType Directory $tmp -Force | Out-Null
 try {
 Invoke-WebRequest -UseBasicParsing -Uri $url -OutFile "$tmp\uv.zip" -TimeoutSec 120
 if((Get-FileHash "$tmp\uv.zip" -Algorithm SHA256).Hash -ne $sha){throw 'runtime verification failed'}
 Expand-Archive "$tmp\uv.zip" -DestinationPath "$tmp\bin"
 $uv=(Get-ChildItem "$tmp\bin" -Recurse -Filter uv.exe | Select-Object -First 1).FullName
 $env:UV_PYTHON_INSTALL_DIR="$base\managed"
 & $uv --no-config venv --managed-python --python 3.12 --seed "$base\py"
 if($LASTEXITCODE -ne 0){throw 'runtime unavailable'}
 $runner="$base\py\Scripts\python.exe"
 } finally {
   $resolved=(Resolve-Path -LiteralPath $tmp).Path
   if((Split-Path $resolved -Parent) -eq (Resolve-Path -LiteralPath $base).Path -and (Split-Path $resolved -Leaf) -match '^[a-f0-9-]{36}$'){
     Remove-Item -LiteralPath $resolved -Recurse -Force
   }
 }
}
& $runner -B -E -s -X utf8 "$PSScriptRoot\start.py" @callArgs
exit $LASTEXITCODE
