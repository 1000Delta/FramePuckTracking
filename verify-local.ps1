# Developer check. Never touches the installed copy, Git tags or GitHub.
$ErrorActionPreference = 'Stop'
$originalPythonPath = $env:PYTHONPATH
Push-Location -LiteralPath $PSScriptRoot
try {
    python -X utf8 -m unittest discover -s tests -v
    if ($LASTEXITCODE) { throw 'Regression tests failed' }
    & .\build-windows.ps1 -StageOnly
    if (Test-Path -LiteralPath 'build/packager/PyInstaller') {
        $env:PYTHONPATH = (Resolve-Path 'build/packager').Path
    }
    $exe = (Resolve-Path 'build/xaml-dist/FramePuckTracking.exe').Path
    @'
from pathlib import Path
import sys
from PyInstaller.archive.readers import CArchiveReader
archive = CArchiveReader(sys.argv[1])
for name in ('XamlHost.dll', 'FrameAskPass.exe', 'controller-utils-pc-puck-arm64'):
    path = Path('build') / name
    key = str(path) if name.endswith('-arm64') else name
    if archive.extract(key) != path.read_bytes():
        raise SystemExit('Unexpected embedded file: ' + name)
if any(Path(name).name.lower() in {'ssh.exe', 'ssh-keygen.exe', 'libcrypto.dll'} for name in archive.toc):
    raise SystemExit('Unexpected embedded OpenSSH component')
'@ | python -X utf8 - $exe
    if ($LASTEXITCODE) { throw 'Package verification failed' }
    $test = Start-Process -FilePath $exe -ArgumentList '--check-ssh' -WindowStyle Hidden -Wait -PassThru
    if ($test.ExitCode) { throw 'System OpenSSH smoke test failed' }
    Get-FileHash -LiteralPath $exe -Algorithm SHA256 | Format-List
} finally {
    $env:PYTHONPATH = $originalPythonPath
    Pop-Location
}
