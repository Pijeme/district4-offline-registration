# Exercise the real helper with synthetic adapters/rules. Never change Windows firewall.
$ErrorActionPreference='Stop'
$helper=Join-Path (Split-Path $PSScriptRoot -Parent) 'windows_setup.ps1'
$testProgram=Join-Path (Split-Path $PSScriptRoot -Parent) '.venv\Scripts\python.exe'
$global:IowoFirewallTest=[pscustomobject]@{rule=$null;ruleAddress='';ruleProgram='';ports=@();elevations=0;cancelRepair=$false}
$global:IowoFirewallTest.ruleAddress='192.168.1.20'
$global:IowoFirewallTest.ruleProgram=$testProgram
$global:IowoFirewallTest.ports=@('5443','5080')
$global:IowoFirewallTest.elevations=0
$global:IowoFirewallTest.cancelRepair=$false
function Get-NetIPAddress { param($AddressFamily) [pscustomobject]@{IPAddress='192.168.1.20'} }
function Get-NetFirewallRule { param($DisplayName,$ErrorAction) $global:IowoFirewallTest.rule }
function Get-NetFirewallAddressFilter { process { [pscustomobject]@{LocalAddress=$global:IowoFirewallTest.ruleAddress} } }
function Get-NetFirewallPortFilter { process { [pscustomobject]@{LocalPort=$global:IowoFirewallTest.ports} } }
function Get-NetFirewallApplicationFilter { process { [pscustomobject]@{Program=$global:IowoFirewallTest.ruleProgram} } }
function Start-Process {
    param($FilePath,$Verb,$ArgumentList,$WindowStyle,[switch]$Wait,[switch]$PassThru)
    if ($Verb -ne 'RunAs' -or -not $Wait -or $WindowStyle -ne 'Hidden') { throw 'Repair must elevate once and wait.' }
    if ($ArgumentList -notcontains 'Firewall' -or $ArgumentList -notcontains '192.168.1.20') { throw 'Incorrect repair arguments.' }
    $global:IowoFirewallTest.elevations++
    if ($global:IowoFirewallTest.cancelRepair) { throw 'Synthetic user cancellation' }
    $global:IowoFirewallTest.rule=[pscustomobject]@{Enabled='True';Action='Allow'}
    $global:IowoFirewallTest.ruleAddress='192.168.1.20'
    $global:IowoFirewallTest.ruleProgram=$testProgram
    [pscustomobject]@{ExitCode=0}
}
function Inspect-Rule {
    $output=& $helper -Action Inspect -HotspotAddress '192.168.1.20' -ProgramPath $testProgram
    $output | ConvertFrom-Json
}
$result=Inspect-Rule
if ($result.firewall_ready -or $global:IowoFirewallTest.elevations -ne 0) { throw 'Inspection must not repair a missing rule.' }
$global:IowoFirewallTest.rule=[pscustomobject]@{Enabled='True';Action='Allow'}
$global:IowoFirewallTest.ruleProgram='C:\synthetic-old-version.exe'
if ((Inspect-Rule).firewall_ready) { throw 'An old application rule must fail verification.' }
$global:IowoFirewallTest.ruleProgram=$testProgram
$global:IowoFirewallTest.ruleAddress='192.168.137.1'
if ((Inspect-Rule).firewall_ready) { throw 'An old address must fail verification.' }
$global:IowoFirewallTest.ruleAddress='192.168.1.20'
$global:IowoFirewallTest.ports=@('5443')
if ((Inspect-Rule).firewall_ready) { throw 'Both registration and certificate setup ports must be verified.' }
$global:IowoFirewallTest.ports=@('5443','5080')
$result=& $helper -Action RepairFirewall -HotspotAddress '192.168.1.20' -ProgramPath $testProgram | ConvertFrom-Json
if (-not $result.ok -or -not $result.firewall_ready -or $global:IowoFirewallTest.elevations -ne 1) { throw ('Repair did not verify the final rule: '+($result | ConvertTo-Json -Compress)+'; elevations='+$global:IowoFirewallTest.elevations) }
$global:IowoFirewallTest.cancelRepair=$true
$result=& $helper -Action RepairFirewall -HotspotAddress '192.168.1.20' -ProgramPath $testProgram | ConvertFrom-Json
if ($result.ok -or $result.firewall_ready -or -not $result.error) { throw 'Cancelled elevation must not claim success.' }
Write-Output 'Phone firewall checks passed: old version, changed address, missing port, manual repair and cancelled approval. No system settings changed.'
