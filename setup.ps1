# Downloads a private copy of Python and ffmpeg for League Prep into the "runtime" folder next to this file.
# Nothing is installed in Windows itself: no admin, no PATH changes, and any Python you already have is left alone.
# Every download is a fixed version from its own project and is only used if its SHA-256 matches.
# Run by Install.cmd, and by the panel's Settings with -Quiet (one status line at a time, no progress bar).
param([switch]$Quiet)
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
$rt = Join-Path $root 'runtime'; $new = Join-Path $rt '_new'; $old = Join-Path $rt '_old'
$sys = Join-Path $env:SystemRoot 'System32'
$files = @(
  @('Python 3.13', 11, 'https://www.python.org/ftp/python/3.13.13/python-3.13.13-embed-amd64.zip', '8766a8775746235e23cf5aee5027ab1060bb981d93110577adcf3508aa0cbd55'),
  @('numpy', 13, 'https://files.pythonhosted.org/packages/45/74/bb9161943fb65caf24e4bb04c788f5c7815e6cb78ac595e7f46781033c82/numpy-2.5.5-cp313-cp313-win_amd64.whl', 'e0608d1585557b68dcb6a70a41654f7536567960afad79d91752d2863b242b68'),
  @('OpenCV', 45, 'https://files.pythonhosted.org/packages/b8/88/763b967f7efd7226b82c9fae16d560cba049b1f0c036647e65c610fd636e/opencv_python_headless-5.0.0.93-cp37-abi3-win_amd64.whl', '829717b6a95554f273e49e357cee3b3a2a26b6f4842fbc1bed2b45bdd8f87e0e'),
  # not used by League Prep itself; add-ons use it
  @('zstandard', 1, 'https://files.pythonhosted.org/packages/54/b8/28fe13779bc242a9b34a3014eb46c4d5ff475ca2c68dcf9e1959f4b60693/zstandard-0.26.0-cp313-cp313-win_amd64.whl', '48e60b83d172f2f47223d906937d8a82e59c03cee79edea749e2cd90cb679f9d'),
  @('ffmpeg 9.1', 120, 'https://github.com/GyanD/codexffmpeg/releases/download/9.1/ffmpeg-9.1-essentials_build.zip', 'b9bbbb3acece000cbeec994f856649354e52c773807841e78908374b24d658fd')
)
$stamp = ($files | ForEach-Object { $_[3] }) -join "`n"
$mark = Join-Path $rt 'versions.txt'
function Say($t) { [Console]::Out.WriteLine($t); [Console]::Out.Flush() }
function Unzip($zip, $to, $more) {
  if (-not (Test-Path $to)) { New-Item -ItemType Directory -Path $to | Out-Null }
  & (Join-Path $sys 'tar.exe') -xf $zip -C $to @more
  if ($LASTEXITCODE) { throw "couldn't unpack $(Split-Path -Leaf $zip)" }
}
function Clear-Own($d) { if (Test-Path -LiteralPath $d) { Remove-Item -LiteralPath $d -Recurse -Force } }   # only _new and _old

try {
  if ((Test-Path $mark) -and ((Get-Content -Raw $mark).Trim() -replace "`r", '') -eq $stamp -and (Test-Path (Join-Path $rt 'python\python.exe')) -and (Test-Path (Join-Path $rt 'ffmpeg\ffmpeg.exe'))) {
    Say 'Python and ffmpeg are already here.'; exit 0
  }
  Clear-Own $new; New-Item -ItemType Directory -Path $new | Out-Null
  $n = 0; $got = @()
  foreach ($f in $files) {
    $n++; Say "Downloading $($f[0]), $($f[1]) MB ($n of $($files.Count))"
    $to = Join-Path $new "$n.zip"
    $bar = if ($Quiet) { '-sS' } else { '--progress-bar' }
    & (Join-Path $sys 'curl.exe') -fL --proto '=https' --proto-redir '=https' --retry 3 --connect-timeout 20 --speed-limit 1000 --speed-time 60 --ssl-revoke-best-effort $bar -o $to $f[2]
    if ($LASTEXITCODE) { throw "couldn't download $($f[0]). Are you online?" }
    $h = [Security.Cryptography.SHA256]::Create(); $st = [IO.File]::OpenRead($to)
    try { $sum = -join ($h.ComputeHash($st) | ForEach-Object { $_.ToString('x2') }) } finally { $st.Close() }
    if ($sum -ne $f[3]) { throw "$($f[0]) isn't the file it should be (checksum)" }
    $got += $to
  }
  Say 'Unpacking'
  $py = Join-Path $new 'python'; $site = Join-Path $py 'Lib\site-packages'
  Unzip $got[0] $py @()
  1..3 | ForEach-Object { Unzip $got[$_] $site @() }
  # its own library, the packages above, and this app's folder; nothing from other Pythons on the PC
  [IO.File]::WriteAllText((Join-Path $py 'python313._pth'), "python313.zip`r`n.`r`nLib\site-packages`r`n..\..`r`n")
  Unzip $got[4] (Join-Path $new 'ffmpeg') @('--strip-components', '2', '*/bin/ffmpeg.exe', '*/bin/ffprobe.exe')
  Unzip $got[4] (Join-Path $new 'ffmpeg') @('--strip-components', '1', '*/LICENSE')

  Say 'Testing'
  & (Join-Path $py 'python.exe') -c 'import cv2, numpy, zstandard'
  if ($LASTEXITCODE) { throw "Python doesn't run on this PC" }
  & (Join-Path $new 'ffmpeg\ffmpeg.exe') -v error -version | Out-Null
  if ($LASTEXITCODE) { throw "ffmpeg doesn't run on this PC" }

  Clear-Own $old; New-Item -ItemType Directory -Path $old | Out-Null
  foreach ($d in 'python', 'ffmpeg') {
    $at = Join-Path $rt $d
    if (Test-Path $at) { Move-Item -LiteralPath $at -Destination (Join-Path $old $d) }
    Move-Item -LiteralPath (Join-Path $new $d) -Destination $at
  }
  [IO.File]::WriteAllText($mark, $stamp)
  Clear-Own $new; Clear-Own $old
  Say 'Python and ffmpeg are ready.'
} catch {
  try { Clear-Own $new } catch {}
  Say "ERROR $($_.Exception.Message)"
  exit 1
}
