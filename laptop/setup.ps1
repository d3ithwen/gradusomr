# One-time setup for running gradusomr from its Google Drive copy on a machine
# without a GPU (Lector reads on the CPU). Double-click laptop\setup.cmd, or:
#
#   powershell -ExecutionPolicy Bypass -File laptop\setup.ps1 [-NoGradus]
#
# It makes two venvs on THIS machine, never in Google Drive (a venv is thousands
# of small files Drive would sync):
#   %USERPROFILE%\gradusomr-cpu\gradusomr   gradusomr, with PyTorch's CPU build
#   %USERPROFILE%\gradusomr-cpu\gradus      Gradus's server packages, for the GUI's
#                                           "Gradus dry run" (-NoGradus skips it)
# GRADUSOMR_VENVS set beforehand puts them elsewhere. Both pin the desktop's
# versions (requirements-*.txt, for Python 3.12). Running it again is safe.
param([switch]$NoGradus)

$ErrorActionPreference = "Stop"
$here = $PSScriptRoot
$venvs = if ($env:GRADUSOMR_VENVS) { $env:GRADUSOMR_VENVS } else { Join-Path $env:USERPROFILE "gradusomr-cpu" }
$torch = "torch==2.14.1"
$torchIndex = "https://download.pytorch.org/whl/cpu"

function Invoke-Checked([string]$exe, [string[]]$arguments) {
    & $exe @arguments
    if ($LASTEXITCODE -ne 0) { throw "failed ($LASTEXITCODE): $exe $($arguments -join ' ')" }
}

function Find-Python {
    # Python 3.12: the py launcher first; "python" may be the Microsoft Store stub
    foreach ($c in @(@{ exe = "py"; pre = @("-3.12") }, @{ exe = "python"; pre = @() }, @{ exe = "python3"; pre = @() })) {
        try {
            $pre = $c.pre
            $v = & $c.exe @pre -c "import sys; print('%d.%d' % sys.version_info[:2])" 2>$null
            if ($LASTEXITCODE -eq 0 -and "$v".Trim() -eq "3.12") { return $c }
        } catch { }
    }
    return $null
}

function New-Venv([hashtable]$py, [string]$dir) {
    $python = Join-Path $dir "Scripts\python.exe"
    if (-not (Test-Path $python)) {
        Write-Host "Making the venv $dir"
        Invoke-Checked $py.exe ($py.pre + @("-m", "venv", $dir))
    }
    Invoke-Checked $python @("-m", "pip", "install", "--upgrade", "--quiet", "pip", "wheel")
    return $python
}

$py = Find-Python
if (-not $py) {
    Write-Host "gradusomr needs Python 3.12, which is not installed here. It installs with:"
    Write-Host "    winget install -e --id Python.Python.3.12"
    $answer = Read-Host "Install it now with winget? (y/n)"
    if ($answer -match "^[yYjJ]") {
        Invoke-Checked "winget" @("install", "-e", "--id", "Python.Python.3.12")
        Write-Host "Python is installed. Close this window and run setup again (a new window sees it)."
    }
    exit 1
}

New-Item -ItemType Directory -Force $venvs | Out-Null

$ours = New-Venv $py (Join-Path $venvs "gradusomr")
Write-Host "Installing PyTorch (CPU) and gradusomr's packages: a few minutes"
Invoke-Checked $ours @("-m", "pip", "install", $torch, "--index-url", $torchIndex)
Invoke-Checked $ours @("-m", "pip", "install", "-r", (Join-Path $here "requirements-gradusomr.txt"))
Invoke-Checked $ours @("-c", "import torch, verovio; print('torch', torch.__version__, '- GPU:', torch.cuda.is_available(), '- verovio', verovio.toolkit().getVersion())")

if (-not $NoGradus) {
    $gradus = New-Venv $py (Join-Path $venvs "gradus")
    Write-Host "Installing Gradus's server packages (for the dry run)"
    Invoke-Checked $gradus @("-m", "pip", "install", "-r", (Join-Path $here "requirements-gradus.txt"))
}

Write-Host ""
Write-Host "Done. Start the GUI with GUI.cmd in the Google Drive folder (or laptop\gui.cmd)."
