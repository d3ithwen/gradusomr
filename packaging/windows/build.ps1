<#
Builds gradusomr's Windows installer: one setup .exe holding a private Python,
CPU PyTorch, every dependency, gradusomr itself and the reader's weights, so
whoever installs it needs nothing else (no Python, no pip, no download).

    powershell -ExecutionPolicy Bypass -File packaging\windows\build.ps1 [-NoSetup]

Needs Python 3.12 to fetch the wheels (`py -3.12`, or -Python) and Inno Setup 6
for the setup (ISCC.exe on PATH, in its usual folders, or -Iscc; -NoSetup stops
before it). Works under $env:GRADUSOMR_HOME\installer (default
~\gradusomr\installer), as everything large of this project:

    cache\                          downloads, kept between builds
    stage\gradusomr\                the app as it is installed; runs as it is (gradusomr.cmd)
    gradusomr-<version>-setup.exe

The installed app is the stage: python\ (Python's embeddable build, its
site-packages pinned by constraints.txt to the dev venv's versions), the
packages gradusomr\ and text2music\, models\lector-v6.1.pt, LICENSE and
NOTICE.txt. Its Python ignores PYTHONPATH and every other PYTHON* variable
and finds the code through python\python312._pth.
#>
param(
    [switch]$NoSetup,
    [string]$Iscc = "",
    [string]$Python = ""
)
$ErrorActionPreference = "Stop"
$ProgressPreference = "SilentlyContinue"        # Invoke-WebRequest crawls with its progress bar

$PyVersion = "3.12.10"                          # the last 3.12 with Windows binaries; the dev venv is 3.12
$PyEmbedSha256 = "4acbed6dd1c744b0376e3b1cf57ce906f9dc9e95e68824584c8099a63025a3c3"   # MD5 as python.org lists it
$Torch = "2.14.1+cpu"                           # the dev venv's torch, without CUDA (2.5 GB less, CPU reads only)
$Reader = "lector-v6.1"
# The C++ runtime that torch, verovio and opencv load. A PC without the Visual C++
# Redistributable has none, so the app carries it beside python.exe (one set, from this PC).
$VcRuntime = "msvcp140.dll", "msvcp140_1.dll", "msvcp140_2.dll", "msvcp140_atomic_wait.dll",
             "msvcp140_codecvt_ids.dll", "vcruntime140.dll", "vcruntime140_1.dll", "vcruntime140_threads.dll",
             "concrt140.dll", "vcomp140.dll"

$here = $PSScriptRoot
$repo = (Resolve-Path (Join-Path $here "..\..")).Path
$home_ = if ($env:GRADUSOMR_HOME) { $env:GRADUSOMR_HOME } else { Join-Path $env:USERPROFILE "gradusomr" }
$data = if ($env:GRADUSOMR_DATA) { $env:GRADUSOMR_DATA } else { Join-Path $home_ "data" }
$work = Join-Path $home_ "installer"
$cache = Join-Path $work "cache"
$app = Join-Path $work "stage\gradusomr"
$py = Join-Path $app "python"
$site = Join-Path $py "Lib\site-packages"
New-Item -ItemType Directory -Force $cache | Out-Null

$version = (Select-String -Path (Join-Path $repo "pyproject.toml") -Pattern '^version = "(.+)"').Matches[0].Groups[1].Value
if ($Python) { $hostPy = $Python; $hostArgs = @() } else { $hostPy = "py"; $hostArgs = @("-3.12") }

function Invoke-Checked([string]$what) {
    if ($LASTEXITCODE -ne 0) { throw "$what failed (exit $LASTEXITCODE)" }
}

function Get-Download([string]$url, [string]$file, [string]$sha256) {
    $dest = Join-Path $cache $file
    if ((Test-Path $dest) -and (Get-FileHash $dest -Algorithm SHA256).Hash -eq $sha256) { return $dest }
    Write-Host "downloading $url"
    Invoke-WebRequest -Uri $url -OutFile "$dest.part" -UseBasicParsing
    $got = (Get-FileHash "$dest.part" -Algorithm SHA256).Hash
    if ($got -ne $sha256) { Remove-Item "$dest.part"; throw "${file}: sha256 $got is not $sha256" }
    Move-Item -Force "$dest.part" $dest
    return $dest
}

function Get-FolderMB([string]$path) {
    [math]::Round((Get-ChildItem $path -Recurse -File | Measure-Object Length -Sum).Sum / 1MB)
}

# --- the Python that fetches the wheels must be a 3.12, as the bundled one ----------
$hostVersion = & $hostPy @hostArgs -c "import sys; print('%d.%d' % sys.version_info[:2])"
Invoke-Checked "the host Python"
if ($hostVersion -ne "3.12") { throw "the wheels are fetched with Python 3.12, not $hostVersion (-Python)" }

# --- a fresh stage --------------------------------------------------------------------
if (Test-Path $app) { Remove-Item -Recurse -Force $app }
New-Item -ItemType Directory -Force $py | Out-Null

Write-Host "Python $PyVersion (embeddable)"
$zip = Get-Download "https://www.python.org/ftp/python/$PyVersion/python-$PyVersion-embed-amd64.zip" `
    "python-$PyVersion-embed-amd64.zip" $PyEmbedSha256
Expand-Archive -Path $zip -DestinationPath $py
# sys.path, exactly: the standard library, site-packages and the app folder (gradusomr, text2music).
# A ._pth also makes this Python isolated: no PYTHONPATH, no user site, no registry.
$pth = @("python312.zip", ".", "Lib\site-packages", "..", "import site")
[IO.File]::WriteAllLines((Join-Path $py "python312._pth"), $pth)

Write-Host "runtime DLLs"
foreach ($dll in $VcRuntime) {
    $src = Join-Path $env:SystemRoot "System32\$dll"
    if (-not (Test-Path $src)) { throw "$dll is not in System32: install the Visual C++ Redistributable (x64) on this PC" }
    Copy-Item -Force $src $py
}

# --- the dependencies, as the dev venv has them, torch without CUDA ---------------------
$deps = & $hostPy @hostArgs -c "import sys, tomllib; print('\n'.join(tomllib.load(open(sys.argv[1], 'rb'))['project']['dependencies']))" (Join-Path $repo "pyproject.toml")
Invoke-Checked "reading pyproject.toml"
Write-Host "pip: torch $Torch and $($deps.Count) dependencies"
& $hostPy @hostArgs -m pip install --target $site --only-binary=:all: --no-compile --disable-pip-version-check `
    --no-warn-script-location --extra-index-url https://download.pytorch.org/whl/cpu `
    -c (Join-Path $here "constraints.txt") "torch==$Torch" @deps
Invoke-Checked "pip install"

# Left out: what only building against them needs (torch's C++
# headers, CMake files and import libraries), the scripts pip wrote for the
# Python that fetched them, OpenCV's video decoder (gradusomr opens no video) and
# music21's corpus of scores (gradusomr uses its intervals and pitches only).
$prune = @("bin", "torch\include", "torch\share")
foreach ($p in $prune) { $f = Join-Path $site $p; if (Test-Path $f) { Remove-Item -Recurse -Force $f } }
Get-ChildItem (Join-Path $site "torch\lib") -Filter *.lib | Remove-Item -Force
Get-ChildItem (Join-Path $site "cv2") -Filter "opencv_videoio_ffmpeg*.dll" | Remove-Item -Force
Get-ChildItem (Join-Path $site "music21\corpus") -Directory |
    Where-Object { -not (Test-Path (Join-Path $_.FullName "__init__.py")) } | Remove-Item -Recurse -Force

# --- gradusomr ------------------------------------------------------------------------
Write-Host "gradusomr $version"
foreach ($pkg in "gradusomr", "text2music") {
    Copy-Item -Recurse (Join-Path $repo $pkg) (Join-Path $app $pkg)
}
Get-ChildItem $app -Recurse -Directory -Filter __pycache__ | Remove-Item -Recurse -Force
Copy-Item (Join-Path $repo "LICENSE") $app
Copy-Item (Join-Path $here "NOTICE.txt") $app
Copy-Item (Join-Path $here "gradusomr.ico") $app
Copy-Item (Join-Path $here "gradusomr.cmd") $app

Write-Host "the reader, $Reader"
$release = & $hostPy @hostArgs -c "import sys; sys.path.insert(0, sys.argv[1]); from gradusomr.model.fetch import RELEASES; print(*RELEASES[sys.argv[2]])" $repo $Reader
Invoke-Checked "reading gradusomr.model.fetch"
$url, $sha = $release -split " "
$weights = Join-Path $data "runs\$Reader\best.pt"            # the one fetched for development, if it is the release
if (-not ((Test-Path $weights) -and (Get-FileHash $weights -Algorithm SHA256).Hash -eq $sha)) {
    $weights = Get-Download $url "$Reader.pt" $sha
}
New-Item -ItemType Directory -Force (Join-Path $app "models") | Out-Null
Copy-Item $weights (Join-Path $app "models\$Reader.pt")

# --- compiled once here: an install under Program Files cannot write __pycache__ -------
Write-Host "compiling"
& (Join-Path $py "python.exe") -m compileall -q -j 0 $site (Join-Path $app "gradusomr") (Join-Path $app "text2music") | Out-Null
Invoke-Checked "compileall"

# --- does it start? -----------------------------------------------------------------------
$probe = "import sys, torch, verovio, cv2, pymupdf, music21, resvg_py; import gradusomr.gui.__main__, gradusomr.infer; " +
         "from gradusomr.paths import checkpoint; assert checkpoint().is_file(), checkpoint(); " +
         "print('python', sys.version.split()[0], '| torch', torch.__version__, '| verovio', verovio.toolkit().getVersion())"
& (Join-Path $py "python.exe") -c $probe
Invoke-Checked "the staged app's imports"
Write-Host "stage: $app ($(Get-FolderMB $app) MB)"

if ($NoSetup) { return }

# --- the setup ----------------------------------------------------------------------------
if (-not $Iscc) {
    $found = Get-Command ISCC.exe -ErrorAction SilentlyContinue
    $Iscc = if ($found) { $found.Source } else {
        @("${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe", "$env:ProgramFiles\Inno Setup 6\ISCC.exe",
          "$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe") | Where-Object { Test-Path $_ } | Select-Object -First 1
    }
}
if (-not $Iscc -or -not (Test-Path $Iscc)) {
    throw "Inno Setup 6 was not found (winget install JRSoftware.InnoSetup, or -Iscc path\to\ISCC.exe); the stage is ready"
}
& $Iscc /Q "/DAppVersion=$version" "/DStage=$app" "/DOutDir=$work" (Join-Path $here "gradusomr.iss")
Invoke-Checked "ISCC"
$setup = Join-Path $work "gradusomr-$version-setup.exe"
Write-Host "setup: $setup ($([math]::Round((Get-Item $setup).Length / 1MB)) MB)"
