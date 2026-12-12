param([switch]$StageOnly)
$ErrorActionPreference = 'Stop'
Push-Location -LiteralPath $PSScriptRoot
$initialPythonPath = $env:PYTHONPATH
try {
    New-Item -ItemType Directory -Path build,dist -Force | Out-Null
    $finder = Join-Path ${env:ProgramFiles(x86)} 'Microsoft Visual Studio\Installer\vswhere.exe'
    $vs = & $finder -latest -products '*' -requires Microsoft.VisualStudio.Component.VC.Tools.x86.x64 -property installationPath
    if (-not $vs) { throw 'Install Visual Studio with Desktop development with C++ and a Windows 10 SDK.' }

    # Split the embedded XML into adjacent string literals to fit MSVC's literal size limit.
    $layout = Get-Content -Raw -Encoding utf8 -LiteralPath 'xaml/Panel.xaml'
    $receiver = Get-Content -Raw -Encoding utf8 -LiteralPath 'xaml/Receiver.xaml'
    $layout = $layout.Replace([string][char]10, ')XAML" LR"XAML(')
    @"
constexpr auto mainLayout = LR"XAML($layout)XAML";
constexpr auto receiverLayout = LR"XAML($receiver)XAML";
"@ | Set-Content -Encoding utf8 -LiteralPath 'build/Layout.h'
    & .\xaml\build-native.cmd $vs
    if ($LASTEXITCODE) { throw 'XAML build failed' }
    if (Test-Path -LiteralPath 'build/packager/PyInstaller') {
        $env:PYTHONPATH = (Resolve-Path 'build/packager').Path
    }
    python -m PyInstaller -y --log-level WARN --distpath build/xaml-dist FramePuckTracking.spec
    if ($LASTEXITCODE) { throw 'Desktop build failed' }
    if ($StageOnly) { return }
    $dest = Join-Path $PSScriptRoot 'dist/FramePuckTracking.exe'
    $stage = Join-Path $PSScriptRoot 'dist/FramePuckTracking.next.exe'
    Copy-Item -LiteralPath 'build/xaml-dist/FramePuckTracking.exe' -Destination $stage -Force
    [System.IO.File]::Move($stage, $dest, $true)
} finally {
    $env:PYTHONPATH = $initialPythonPath
    Pop-Location
}
