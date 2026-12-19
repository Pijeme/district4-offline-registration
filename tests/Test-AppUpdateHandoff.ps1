$ErrorActionPreference='Stop'
$projectRoot=Split-Path $PSScriptRoot -Parent
$testRoot=Join-Path $env:TEMP ('iowo-update-handoff-'+[guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Path $testRoot -Force | Out-Null
$compiler=Join-Path $env:WINDIR 'Microsoft.NET\Framework64\v4.0.30319\csc.exe'
$productKey='HKCU:\Software\IOWO Offline Update Test'
$uninstallKey='HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\IOWO Offline Update Test'
$shortcutPaths=@((Join-Path ([Environment]::GetFolderPath('Desktop')) 'IOWO Offline Update Test.lnk'),(Join-Path ([Environment]::GetFolderPath('Programs')) 'IOWO Offline Update Test.lnk'))
if ((Test-Path -LiteralPath $productKey) -or (Test-Path -LiteralPath $uninstallKey)) { throw 'A previous isolated update test must be cleaned up first.' }
foreach ($shortcut in $shortcutPaths) { if (Test-Path -LiteralPath $shortcut) { throw 'An isolated test shortcut already exists.' } }
$oldDataDirectory=$env:IOWO_DATA_DIR
$results=[ordered]@{ok=$false;test_root=$testRoot;live_data_untouched=$true}
function Compile-App([string]$Directory,[string]$Version,[string]$Output) {
    $source=Join-Path $Directory ([guid]::NewGuid().ToString('N')+'.cs')
    @"
using System; using System.IO;
class TestApp { [STAThread] static int Main(string[] args) {
 if(args.Length==2 && args[0]=="--version-report") { File.WriteAllText(args[1],"{\"version\":\"$Version\"}"); return 0; }
 File.WriteAllText(Path.Combine(AppDomain.CurrentDomain.BaseDirectory,"launched-$Version.txt"),"test"); return 0;
} }
"@ | Set-Content -LiteralPath $source -Encoding UTF8
    & $compiler /nologo /target:winexe "/out:$Output" $source
    if ($LASTEXITCODE -ne 0) { throw 'Could not compile the synthetic app.' }
}
try {
    foreach ($scenario in @('success','failure','wrong-version')) {
        $scenarioRoot=Join-Path $testRoot $scenario
        $installDir=Join-Path $scenarioRoot 'program files'
        $dataDir=Join-Path $scenarioRoot 'data'
        $updateRoot=Join-Path $dataDir 'updates'
        $job=Join-Path $updateRoot ('handoff-'+[guid]::NewGuid().ToString('N'))
        $packageDir=Join-Path $updateRoot 'v0.3.1'
        New-Item -ItemType Directory -Path $installDir,$job,$packageDir -Force | Out-Null
        $env:IOWO_DATA_DIR=$dataDir
        $dataMarker=Join-Path $dataDir 'registration.db'
        'synthetic registration data: preserve me' | Set-Content -LiteralPath $dataMarker
        $oldApp=Join-Path $installDir 'IOWO Offline Registration 0.3.0.exe'
        Compile-App $scenarioRoot '0.3.0' $oldApp
        $payload=Join-Path $scenarioRoot 'next.exe'
        $actualVersion=if ($scenario -eq 'wrong-version') {'0.3.2'} else {'0.3.1'}
        Compile-App $scenarioRoot $actualVersion $payload
        'old program guide' | Set-Content -LiteralPath (Join-Path $installDir 'README.md')
        'old uninstall marker' | Set-Content -LiteralPath (Join-Path $installDir 'Uninstall.exe')
        foreach ($shortcut in $shortcutPaths) { 'old shortcut marker' | Set-Content -LiteralPath $shortcut }
        New-Item -Path $productKey -Force | Out-Null
        New-ItemProperty -LiteralPath $productKey -Name InstallDir -Value $installDir -PropertyType String -Force | Out-Null
        New-Item -Path $uninstallKey -Force | Out-Null
        New-ItemProperty -LiteralPath $uninstallKey -Name DisplayVersion -Value '0.3.0' -PropertyType String -Force | Out-Null
        $bytes=[Convert]::ToBase64String([IO.File]::ReadAllBytes($payload))
        $returnCode=if ($scenario -eq 'failure') {17} else {0}
        $installerSource=Join-Path $scenarioRoot 'installer.cs'
        @"
using System; using System.IO; using Microsoft.Win32;
class TestInstaller { [STAThread] static int Main() {
 string command=Environment.CommandLine; string folder=command.Substring(command.IndexOf("/D=",StringComparison.Ordinal)+3).Trim().Trim('"');
 File.WriteAllBytes(Path.Combine(folder,"IOWO Offline Registration 0.3.1.exe"),Convert.FromBase64String("$bytes"));
 File.WriteAllText(Path.Combine(folder,"README.md"),"new program guide");
 using(var key=Registry.CurrentUser.OpenSubKey(@"Software\Microsoft\Windows\CurrentVersion\Uninstall\IOWO Offline Update Test",true)) { key.SetValue("DisplayVersion","0.3.1"); }
 return $returnCode;
} }
"@ | Set-Content -LiteralPath $installerSource -Encoding UTF8
        $installer=Join-Path $packageDir 'IOWO-Offline-Registration-Update.exe'
        & $compiler /nologo /target:winexe "/out:$installer" $installerSource
        if ($LASTEXITCODE -ne 0) { throw 'Could not compile the synthetic installer.' }
        Copy-Item -LiteralPath (Join-Path $projectRoot 'Start-AppUpdate.ps1') -Destination (Join-Path $job 'Start-AppUpdate.ps1')
        $request=[ordered]@{pid=2147483646;current_version='0.3.0';version='0.3.1';install_dir=$installDir;current_exe=$oldApp;installer=$installer;
            sha256=(Get-FileHash -LiteralPath $installer -Algorithm SHA256).Hash.ToLowerInvariant();size=(Get-Item -LiteralPath $installer).Length;data_backup='synthetic-backup.zip'}
        $requestPath=Join-Path $job 'request.json'
        $request | ConvertTo-Json | Set-Content -LiteralPath $requestPath -Encoding UTF8
        $helperProcess=Start-Process -FilePath 'powershell.exe' -ArgumentList @('-NoProfile','-ExecutionPolicy','Bypass','-File',('"'+(Join-Path $job 'Start-AppUpdate.ps1')+'"'),'-RequestFile',('"'+$requestPath+'"'),'-TestMode') -WindowStyle Hidden -Wait -PassThru
        $outcome=Get-Content -LiteralPath (Join-Path $updateRoot 'last-result.json') -Raw | ConvertFrom-Json
        $expectedSuccess=$scenario -eq 'success'
        if ($outcome.ok -ne $expectedSuccess) { throw "Unexpected update outcome for $scenario : $($outcome.message)" }
        if ((Get-Content -LiteralPath $dataMarker -Raw).Trim() -ne 'synthetic registration data: preserve me') { throw 'Synthetic registration data changed.' }
        $restarted=if ($expectedSuccess) {'0.3.1'} else {'0.3.0'}
        $deadline=[DateTime]::UtcNow.AddSeconds(8)
        while (-not (Test-Path -LiteralPath (Join-Path $installDir "launched-$restarted.txt")) -and [DateTime]::UtcNow -lt $deadline) { Start-Sleep -Milliseconds 100 }
        if (-not (Test-Path -LiteralPath (Join-Path $installDir "launched-$restarted.txt"))) { throw 'The correct application was not restarted.' }
        if (-not $expectedSuccess) {
            if ((Get-Content -LiteralPath (Join-Path $installDir 'README.md') -Raw).Trim() -ne 'old program guide') { throw 'Previous program files were not restored.' }
            if ((Get-ItemProperty -LiteralPath $uninstallKey).DisplayVersion -ne '0.3.0') { throw 'Previous Windows Apps registration was not restored.' }
            if (Test-Path -LiteralPath (Join-Path $installDir 'IOWO Offline Registration 0.3.1.exe')) { throw 'Failed new application was not removed.' }
        }
        $results[$scenario]=$true
    }
    $results.ok=$true
} finally {
    $env:IOWO_DATA_DIR=$oldDataDirectory
    foreach ($shortcut in $shortcutPaths) { if (Test-Path -LiteralPath $shortcut) { Remove-Item -LiteralPath $shortcut -Force } }
    foreach ($key in @($productKey,$uninstallKey)) { if (Test-Path -LiteralPath $key) { Remove-Item -LiteralPath $key -Force } }
    $results | ConvertTo-Json | Set-Content -LiteralPath (Join-Path $projectRoot 'build\update-handoff-tests.json') -Encoding UTF8
}
Write-Host 'Synthetic success, failure rollback, wrong-version rollback, restart and data preservation passed.'
