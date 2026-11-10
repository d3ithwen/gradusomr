# One-time setup of the gradusomr environment on this machine.
#
#   powershell -ExecutionPolicy Bypass -File setup.ps1 [-Cuda cu126|cpu]
#
# The venv lives OUTSIDE the repo, under $env:GRADUSOMR_HOME (default
# ~\gradusomr); data under GRADUSOMR_DATA (default $GRADUSOMR_HOME\data).
# Not under AppData: run from inside the Claude desktop app (an MSIX package),
# whatever is written to %LOCALAPPDATA% lands in the app's private copy, which
# a double-click or another terminal never sees. cu126 serves the RTX 2080 Ti (sm_75).
param([string]$Cuda = "cu126")

$ErrorActionPreference = "Stop"
$home_ = if ($env:GRADUSOMR_HOME) { $env:GRADUSOMR_HOME } else { Join-Path $env:USERPROFILE "gradusomr" }
$venv = Join-Path $home_ "venv"
New-Item -ItemType Directory -Force (Join-Path $home_ "data") | Out-Null
if (-not (Test-Path (Join-Path $venv "Scripts\python.exe"))) { & python -m venv $venv }
$py = Join-Path $venv "Scripts\python.exe"
& $py -m pip install --upgrade pip wheel | Out-Null
if ($Cuda -eq "cpu") { & $py -m pip install torch --index-url https://download.pytorch.org/whl/cpu }
else { & $py -m pip install torch --index-url "https://download.pytorch.org/whl/$Cuda" }
Push-Location $PSScriptRoot
try { & $py -m pip install -e ".[dev]" } finally { Pop-Location }
& $py -c "import torch, verovio; print('torch', torch.__version__, 'cuda', torch.cuda.is_available(), 'verovio', verovio.toolkit().getVersion())"
