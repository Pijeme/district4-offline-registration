param(
    [ValidateSet('Inspect','Start','Firewall','RepairFirewall','Printers','Clients','Networks')][string]$Action='Inspect',
    [int]$SecurePort=5443,
    [int]$SetupPort=5080,
    [string]$HotspotAddress='',
    [string]$ProgramPath=''
)
$ErrorActionPreference='Stop'
$OutputEncoding=[Console]::OutputEncoding=New-Object System.Text.UTF8Encoding($false)
if ($Action -eq 'Printers') {
    try {
        $printers=@(Get-CimInstance Win32_Printer | Select-Object Name,Default,WorkOffline,PrinterStatus)
        @{ok=$true;printers=$printers} | ConvertTo-Json -Depth 5 -Compress
    } catch { @{ok=$false;error='Windows printer information is unavailable.'} | ConvertTo-Json -Compress }
    exit
}
if ($Action -eq 'Networks') {
    try {
        # Only active physical LAN/Wi-Fi adapters; never advertise VPN or virtual interfaces.
        $interfaces=@(foreach ($adapter in @(Get-NetAdapter -Physical | Where-Object { $_.Status -eq 'Up' })) {
            $kind=if ([int]$adapter.NdisPhysicalMedium -eq 9 -or [int]$adapter.NdisPhysicalMedium -eq 1) { 'wifi' } else { 'lan' }
            foreach ($address in @(Get-NetIPAddress -InterfaceIndex $adapter.ifIndex -AddressFamily IPv4 -ErrorAction SilentlyContinue)) {
                $parsed=[Net.IPAddress]::Parse($address.IPAddress)
                $bytes=$parsed.GetAddressBytes()
                $private=($bytes[0] -eq 10 -or ($bytes[0] -eq 172 -and $bytes[1] -ge 16 -and $bytes[1] -le 31) -or ($bytes[0] -eq 192 -and $bytes[1] -eq 168))
                if ($private -and [string]$address.AddressState -eq 'Preferred') {
                    @{IPAddress=$address.IPAddress;InterfaceAlias=$adapter.Name;InterfaceGuid=[string]$adapter.InterfaceGuid;PrefixLength=$address.PrefixLength;kind=$kind}
                }
            }
        })
        @{ok=$true;addresses=$interfaces} | ConvertTo-Json -Depth 5 -Compress
    } catch { @{ok=$false;error='Windows could not inspect local LAN and Wi-Fi adapters.';addresses=@()} | ConvertTo-Json -Compress }
    exit
}
if ($Action -in @('Firewall','RepairFirewall')) {
    $parsedAddress=$null
    if (-not [Net.IPAddress]::TryParse($HotspotAddress,[ref]$parsedAddress) -or $parsedAddress.AddressFamily -ne [Net.Sockets.AddressFamily]::InterNetwork) { throw 'Choose a valid detected hotspot IPv4 address.' }
    $matchingAddress=Get-NetIPAddress -AddressFamily IPv4 | Where-Object { $_.IPAddress -eq $HotspotAddress }
    if (-not $matchingAddress) { throw 'This address does not belong to the laptop.' }
    $resolvedProgram=(Resolve-Path -LiteralPath $ProgramPath).Path
    if ($Action -eq 'RepairFirewall') {
        try {
            # This branch runs only after the administrator clicks Repair.
            # Wait for elevation to finish before verifying the actual rule.
            $repairArguments=@('-NoProfile','-NonInteractive','-ExecutionPolicy','Bypass','-File',('"'+$PSCommandPath+'"'),
                '-Action','Firewall','-HotspotAddress',$HotspotAddress,'-SecurePort',[string]$SecurePort,
                '-SetupPort',[string]$SetupPort,'-ProgramPath',('"'+$resolvedProgram+'"'))
            $repairProcess=Start-Process -FilePath 'powershell.exe' -Verb RunAs -ArgumentList $repairArguments -WindowStyle Hidden -Wait -PassThru
            if ($repairProcess.ExitCode -ne 0) { throw 'Windows could not configure phone access. Approve the administrator prompt and try again.' }
            # The inspection branch below verifies the new app, address and ports.
            $Action='Inspect'
        } catch {
            @{ok=$false;firewall_ready=$false;error='Windows did not complete firewall repair. Approve the administrator prompt, then retry.'} | ConvertTo-Json -Compress
            exit
        }
    } else {
    $ruleName='IOWO Offline Registration - Local Hotspot'
    $oldRule=Get-NetFirewallRule -DisplayName $ruleName -ErrorAction SilentlyContinue
    if ($oldRule) { $oldRule | Remove-NetFirewallRule }
    New-NetFirewallRule -DisplayName $ruleName -Direction Inbound -Action Allow -Protocol TCP -LocalPort @($SecurePort,$SetupPort) -LocalAddress $HotspotAddress -RemoteAddress LocalSubnet -Program $resolvedProgram -Profile Any | Out-Null
    @{ok=$true;message='Local hotspot firewall rule configured.'} | ConvertTo-Json -Compress
    exit
    }
}
function Await-Operation($Operation,$ResultType) {
    $method=[System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object { $_.Name -eq 'AsTask' -and $_.IsGenericMethod -and $_.GetGenericArguments().Count -eq 1 -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' } | Select-Object -First 1
    $task=$method.MakeGenericMethod($ResultType).Invoke($null,@($Operation))
    if (-not $task.Wait(20000)) { throw 'Windows did not finish preparing the hotspot in time.' }
    return $task.Result
}
function Test-PhoneFirewall($Address) {
    $rule=Get-NetFirewallRule -DisplayName 'IOWO Offline Registration - Local Hotspot' -ErrorAction SilentlyContinue
    if (-not $rule -or -not $Address -or [string]$rule.Enabled -ne 'True' -or [string]$rule.Action -ne 'Allow') { return $false }
    $ruleAddresses=@($rule | Get-NetFirewallAddressFilter | Select-Object -ExpandProperty LocalAddress)
    $rulePorts=@($rule | Get-NetFirewallPortFilter | Select-Object -ExpandProperty LocalPort)
    $ready=($ruleAddresses -contains $Address -and $rulePorts -contains [string]$SecurePort -and $rulePorts -contains [string]$SetupPort)
    if ($ProgramPath) {
        $rulePrograms=@($rule | Get-NetFirewallApplicationFilter | Select-Object -ExpandProperty Program)
        $ready=($ready -and $rulePrograms -contains $ProgramPath)
    }
    return $ready
}
if ($Action -eq 'Inspect' -and $HotspotAddress) {
    try {
        $present=Get-NetIPAddress -AddressFamily IPv4 | Where-Object { $_.IPAddress -eq $HotspotAddress }
        $ready=[bool]($present -and (Test-PhoneFirewall $HotspotAddress))
        $message=if ($ready) { 'Windows allows the current app and laptop address.' } elseif (-not $present) {
            'The saved address no longer belongs to this laptop. Retry connection to use its current Wi-Fi address.'
        } else { 'Windows has no verified rule for this app and address. An update or network change can invalidate the old rule. Choose Repair phone connections and approve the Windows prompt.' }
        @{ok=[bool]$present;firewall_ready=$ready;firewall_message=$message} | ConvertTo-Json -Compress
    } catch { @{ok=$false;firewall_ready=$false;error='Windows could not verify the local phone firewall rule.'} | ConvertTo-Json -Compress }
    exit
}
try {
    Add-Type -AssemblyName System.Runtime.WindowsRuntime
    $null=[Windows.Networking.Connectivity.NetworkInformation,Windows.Networking.Connectivity,ContentType=WindowsRuntime]
    $null=[Windows.Networking.NetworkOperators.NetworkOperatorTetheringManager,Windows.Networking.NetworkOperators,ContentType=WindowsRuntime]
    $null=[Windows.Networking.NetworkOperators.NetworkOperatorTetheringOperationResult,Windows.Networking.NetworkOperators,ContentType=WindowsRuntime]
    $profiles=@([Windows.Networking.Connectivity.NetworkInformation]::GetConnectionProfiles())
    $internet=[Windows.Networking.Connectivity.NetworkInformation]::GetInternetConnectionProfile()
    if ($internet) { $profiles=@($internet)+@($profiles | Where-Object { $_.ProfileName -ne $internet.ProfileName }) }
    $manager=$null
    $fallback=$null
    $capability='NoConnectionProfile'
    foreach ($profile in $profiles) {
        try {
            $candidate=[Windows.Networking.NetworkOperators.NetworkOperatorTetheringManager]::CreateFromConnectionProfile($profile)
            $capability=[string][Windows.Networking.NetworkOperators.NetworkOperatorTetheringManager]::GetTetheringCapabilityFromConnectionProfile($profile)
            if ([string]$candidate.TetheringOperationalState -eq 'On') { $manager=$candidate;break }
            if (-not $fallback -and $capability -eq 'Enabled') { $fallback=$candidate }
        } catch { }
    }
    if (-not $manager) { $manager=$fallback }
    if (-not $manager) { throw "Windows hotspot control is unavailable ($capability). Open Mobile hotspot settings, turn it on, and click Retry preparation. A completely disconnected upstream adapter may need manual preparation." }
    $alreadyOn=([string]$manager.TetheringOperationalState -eq 'On')
    if ($Action -eq 'Start' -and -not $alreadyOn) {
        $result=Await-Operation ($manager.StartTetheringAsync()) ([Windows.Networking.NetworkOperators.NetworkOperatorTetheringOperationResult])
        if ([string]$result.Status -ne 'Success') { throw "Windows could not start the hotspot: $($result.Status). $($result.AdditionalErrorMessage)" }
    }
    $isOn=([string]$manager.TetheringOperationalState -eq 'On')
    if ($Action -eq 'Clients') {
        # Read the actual Wi-Fi associations, including phones with no browser open.
        # Do not enable the hotspot, request its password, or inspect firewall rules.
        $devices=@()
        if ($isOn) {
            $null=[Windows.Networking.NetworkOperators.NetworkOperatorTetheringClient,Windows.Networking.NetworkOperators,ContentType=WindowsRuntime]
            $devices=@(foreach ($client in $manager.GetTetheringClients()) {
                $hostNames=@(foreach ($hostName in $client.HostNames) { [string]$hostName.DisplayName })
                @{mac=[string]$client.MacAddress;hostnames=$hostNames}
            })
        }
        @{ok=$true;hotspot_on=$isOn;count=$devices.Count;devices=$devices} | ConvertTo-Json -Depth 5 -Compress
        exit
    }
    $configuration=$manager.GetCurrentAccessPointConfiguration()
    $addresses=@()
    $attempts=if ($Action -eq 'Start' -and $isOn) { 16 } else { 1 }
    for ($attempt=0;$attempt -lt $attempts;$attempt++) {
        $adapters=@(Get-NetAdapter -IncludeHidden | Where-Object { $_.Status -eq 'Up' -and $_.InterfaceDescription -match 'Wi-Fi Direct|WiFi Direct|Wireless.*Virtual' })
        $addresses=@(foreach ($adapter in $adapters) {
            Get-NetIPAddress -InterfaceIndex $adapter.ifIndex -AddressFamily IPv4 -ErrorAction SilentlyContinue | Where-Object { $_.IPAddress -notlike '169.254.*' -and $_.IPAddress -ne '127.0.0.1' } | Select-Object IPAddress,InterfaceAlias,PrefixLength
        })
        if ($addresses.Count -gt 0) { break }
        Start-Sleep -Milliseconds 500
    }
    $firewallReady=if ($addresses.Count -gt 0) { Test-PhoneFirewall $addresses[0].IPAddress } else { $false }
    # Password is returned only to the local launcher to construct its Wi-Fi QR.
    # The launcher never writes this response or password into its diagnostics log.
    $wifiPassword=if ($Action -eq 'Start') { $configuration.Passphrase } else { '' }
    @{ok=$isOn;already_on=$alreadyOn;state=[string]$manager.TetheringOperationalState;ssid=$configuration.Ssid;password=$wifiPassword;addresses=$addresses;clients=$manager.ClientCount;max_clients=$manager.MaxClientCount;firewall_ready=$firewallReady} | ConvertTo-Json -Depth 5 -Compress
} catch {
    @{ok=$false;error=$_.Exception.Message;addresses=@()} | ConvertTo-Json -Depth 5 -Compress
}
