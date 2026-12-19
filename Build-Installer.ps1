param(
    [switch]$RebuildApp,
    [switch]$TestInstaller
)
$ErrorActionPreference='Stop'
$projectRoot=$PSScriptRoot
$versionMatch=[regex]::Match([IO.File]::ReadAllText((Join-Path $projectRoot 'launcher.py')),"(?m)^APP_VERSION='(\d+\.\d+\.\d+)'\r?$")
if (-not $versionMatch.Success) { throw 'Cannot read the application version from launcher.py.' }
$appVersion=$versionMatch.Groups[1].Value
$pythonPath=Join-Path $projectRoot '.venv\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $pythonPath)) {
    throw 'Prepare .venv with requirements-build.txt first; see README.md.'
}
$appExecutable=Join-Path $projectRoot "dist\IOWO Offline Registration $appVersion.exe"
if ($RebuildApp -or -not (Test-Path -LiteralPath $appExecutable)) {
    & $pythonPath -m PyInstaller --noconfirm (Join-Path $projectRoot 'IOWO-Offline.spec')
    if ($LASTEXITCODE -ne 0) { throw 'Application build failed.' }
}

$toolDirectory=Join-Path $projectRoot 'build\installer-tools'
$prerequisiteDirectory=Join-Path $projectRoot 'build\installer-prerequisites'
New-Item -ItemType Directory -Path $toolDirectory,$prerequisiteDirectory -Force | Out-Null
$compilerArchive=Join-Path $toolDirectory 'nsis-3.13.zip'
$compilerHash='BA63DFFC4410EE89193E1CB5A41989991BD77C61068DA17E3156D136B7B0B3D8'
$compilerUrl='https://downloads.sourceforge.net/project/nsis/NSIS%203/3.13/nsis-3.13.zip'
if (-not (Test-Path -LiteralPath $compilerArchive)) {
    Invoke-WebRequest -Uri $compilerUrl -OutFile $compilerArchive -UseBasicParsing
}
if ((Get-FileHash -LiteralPath $compilerArchive -Algorithm SHA256).Hash -ne $compilerHash) {
    throw 'The portable NSIS compiler archive does not match the pinned official download.'
}
# Extract the verified portable compiler without installing a development tool.
Expand-Archive -LiteralPath $compilerArchive -DestinationPath $toolDirectory -Force
$compilerPath=Join-Path $toolDirectory 'nsis-3.13\makensis.exe'
$runtimePath=Join-Path $prerequisiteDirectory 'MicrosoftEdgeWebView2RuntimeInstallerX64.exe'
$runtimeUrl='https://go.microsoft.com/fwlink/?linkid=2124701'
if (-not (Test-Path -LiteralPath $runtimePath)) {
    Invoke-WebRequest -Uri $runtimeUrl -OutFile $runtimePath -UseBasicParsing
}
$runtimeSignature=Get-AuthenticodeSignature -LiteralPath $runtimePath
if ($runtimeSignature.Status -ne 'Valid' -or $runtimeSignature.SignerCertificate.Subject -notmatch 'O=Microsoft Corporation') {
    throw 'The included WebView2 runtime must have a valid Microsoft signature.'
}

$iconScript=@'
from PIL import Image
import sys
Image.open(sys.argv[1]).save(sys.argv[2], format='ICO', sizes=[(16,16),(32,32),(48,48),(64,64),(128,128),(256,256)])
'@
$iconScript | & $pythonPath - (Join-Path $projectRoot 'static\img\logo.png') (Join-Path $toolDirectory 'setup.ico')
if ($LASTEXITCODE -ne 0) { throw 'Installer icon generation failed.' }

$compilerArguments=@('/V3',"/DPROJECT_ROOT=$projectRoot","/DAPP_VERSION=$appVersion")
if ($TestInstaller) { $compilerArguments+='/DTEST_INSTALLER' }
$compilerArguments+=(Join-Path $projectRoot 'installer\IOWO-Offline.nsi')
& $compilerPath @compilerArguments
if ($LASTEXITCODE -ne 0) { throw 'Installer compilation failed.' }
if (-not $TestInstaller) {
    $updateArguments=@('/V3',"/DPROJECT_ROOT=$projectRoot","/DAPP_VERSION=$appVersion",'/DUPDATE_ONLY',(Join-Path $projectRoot 'installer\IOWO-Offline.nsi'))
    & $compilerPath @updateArguments
    if ($LASTEXITCODE -ne 0) { throw 'Update installer compilation failed.' }
}

if ($TestInstaller) {
    $installerPath=Join-Path $projectRoot 'build\installer-test-setup.exe'
} else {
    $installerPath=Join-Path $projectRoot "dist\IOWO Offline Registration Setup $appVersion.exe"
    $installerHash=(Get-FileHash -LiteralPath $installerPath -Algorithm SHA256).Hash
    "$installerHash  $([IO.Path]::GetFileName($installerPath))" | Set-Content -LiteralPath ($installerPath+'.sha256') -Encoding ASCII
    $buildReceipt=[ordered]@{
        version=$appVersion
        installer=$installerPath
        installer_sha256=$installerHash
        installer_bytes=(Get-Item -LiteralPath $installerPath).Length
        application_sha256=(Get-FileHash -LiteralPath $appExecutable -Algorithm SHA256).Hash
        update_installer=(Join-Path $projectRoot 'dist\IOWO-Offline-Registration-Update.exe')
        update_sha256=(Get-FileHash -LiteralPath (Join-Path $projectRoot 'dist\IOWO-Offline-Registration-Update.exe') -Algorithm SHA256).Hash
        update_bytes=(Get-Item -LiteralPath (Join-Path $projectRoot 'dist\IOWO-Offline-Registration-Update.exe')).Length
        runtime_sha256=(Get-FileHash -LiteralPath $runtimePath -Algorithm SHA256).Hash
        runtime_publisher=$runtimeSignature.SignerCertificate.Subject
        runtime_source=$runtimeUrl
        compiler_source=$compilerUrl
        compiler_sha256=$compilerHash
        files=@([IO.Path]::GetFileName($appExecutable),'README.md','Getting-started.txt','Uninstall.exe')
    }
    $buildReceipt | ConvertTo-Json -Depth 4 | Set-Content -LiteralPath (Join-Path $projectRoot 'build\installer-build.json') -Encoding UTF8
}
Write-Host "Built: $installerPath"
