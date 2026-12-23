# Dot-source before working:  . .\ml\photo\env.ps1
# Keeps the environment, caches, weights and datasets off the C: drive.
if (-not $env:CIVIX_PHOTO_DATA) { throw 'Set $env:CIVIX_PHOTO_DATA to your data folder first (see ml/photo/HANDOVER.md).' }
$root = $env:CIVIX_PHOTO_DATA
$env:CIVIX_PHOTO_DATA = $root
$env:PIP_CACHE_DIR = "$root\cache\pip"
$env:TORCH_HOME = "$root\cache\torch"
$env:HF_HOME = "$root\cache\huggingface"
$env:TMP = "$root\cache\tmp"
$env:TEMP = $env:TMP
New-Item -ItemType Directory -Force $env:PIP_CACHE_DIR, $env:TORCH_HOME, $env:HF_HOME, $env:TMP | Out-Null
$activate = "$root\venv\Scripts\Activate.ps1"
if (Test-Path $activate) { . $activate }
# Ultralytics keeps settings, weights and runs here, not under C:\Users
$env:YOLO_CONFIG_DIR = "$root\cache\ultralytics"
$env:PYTHONUTF8 = '1'
New-Item -ItemType Directory -Force $env:YOLO_CONFIG_DIR | Out-Null
