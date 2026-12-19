$ErrorActionPreference='Stop'
$versionMatch=[regex]::Match([IO.File]::ReadAllText((Join-Path $PSScriptRoot 'launcher.py')),"(?m)^APP_VERSION='(\d+\.\d+\.\d+)'\r?$")
if (-not $versionMatch.Success) { throw 'Cannot read the application version from launcher.py.' }
$appVersion=$versionMatch.Groups[1].Value
$sourceExecutable=Join-Path $PSScriptRoot "dist\IOWO Offline Registration $appVersion.exe"
if (-not (Test-Path -LiteralPath $sourceExecutable)) { throw 'Build or obtain the dist executable before installing.' }
# Installation checks the embedded renderer once. Event startup never downloads it.
$runtimeFound=$false
foreach ($runtimeRegistry in @('HKCU:\SOFTWARE\Microsoft\EdgeUpdate\Clients','HKLM:\SOFTWARE\Microsoft\EdgeUpdate\Clients','HKLM:\SOFTWARE\WOW6432Node\Microsoft\EdgeUpdate\Clients')) {
    foreach ($runtimeKey in @(Get-ChildItem -LiteralPath $runtimeRegistry -ErrorAction SilentlyContinue)) {
        $runtimeInfo=Get-ItemProperty -LiteralPath $runtimeKey.PSPath -ErrorAction SilentlyContinue
        if ($runtimeInfo.name -eq 'Microsoft Edge WebView2 Runtime' -and $runtimeInfo.pv -and $runtimeInfo.pv -ne '0.0.0.0') { $runtimeFound=$true }
    }
}
if (-not $runtimeFound) {
    $runtimeInstaller=Join-Path $PSScriptRoot 'MicrosoftEdgeWebView2RuntimeInstallerX64.exe'
    if (Test-Path -LiteralPath $runtimeInstaller) {
        $runtimeProcess=Start-Process -FilePath $runtimeInstaller -ArgumentList '/silent','/install' -WindowStyle Hidden -Wait -PassThru
        if ($runtimeProcess.ExitCode -ne 0) { throw 'WebView2 installation did not finish. Install the Microsoft WebView2 Evergreen Standalone Runtime before opening the software.' }
    } else {
        throw 'Microsoft WebView2 Runtime is required for the embedded workspace. Download the x64 Evergreen Standalone Installer from https://developer.microsoft.com/microsoft-edge/webview2/ and save it here as MicrosoftEdgeWebView2RuntimeInstallerX64.exe, then run Install.cmd again. This is a one-time installation; registration works offline afterward.'
    }
}
$installDirectory=Join-Path $env:LOCALAPPDATA 'Programs\IOWO Offline Registration'
New-Item -ItemType Directory -Path $installDirectory -Force | Out-Null
$targetExecutable=Join-Path $installDirectory "IOWO Offline Registration $appVersion.exe"
Copy-Item -LiteralPath $sourceExecutable -Destination $targetExecutable -Force
Copy-Item -LiteralPath (Join-Path $PSScriptRoot 'README.md') -Destination (Join-Path $installDirectory 'README.md') -Force
$shell=New-Object -ComObject WScript.Shell
$shortcutFolders=@([Environment]::GetFolderPath('Desktop'),[Environment]::GetFolderPath('Programs'))
foreach ($shortcutFolder in $shortcutFolders) {
    $shortcut=$shell.CreateShortcut((Join-Path $shortcutFolder 'IOWO Offline Registration.lnk'))
    $shortcut.TargetPath=$targetExecutable
    $shortcut.WorkingDirectory=$installDirectory
    $shortcut.Description='Offline delegate registration, manual printing and manual website synchronization'
    $shortcut.Save()
}
Write-Host "Installed: $targetExecutable"
Write-Host 'Desktop and Start Menu shortcuts created. Existing registration data was not changed.'
Write-Host 'Open IOWO Offline Registration to prepare All Wi-Fi or your later saved local connection.'
