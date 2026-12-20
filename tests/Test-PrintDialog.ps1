param([string]$HelperPath=(Join-Path (Split-Path $PSScriptRoot -Parent) 'windows_print.ps1'),[switch]$AcceptSettings,[switch]$VirtualPdf,[switch]$OpenProperties,[string]$PrinterName='Microsoft Print to PDF')
$ErrorActionPreference='Stop'
Add-Type -AssemblyName System.Windows.Forms,System.Drawing
Add-Type -TypeDefinition @'
using System;
using System.Text;
using System.Collections.Generic;
using System.Runtime.InteropServices;
public static class IowoDialogTest {
    private delegate bool Callback(IntPtr hwnd, IntPtr param);
    [DllImport("user32.dll")] private static extern bool EnumWindows(Callback callback, IntPtr param);
    [DllImport("user32.dll")] private static extern bool EnumChildWindows(IntPtr parent, Callback callback, IntPtr param);
    [DllImport("user32.dll", CharSet=CharSet.Unicode)] private static extern int GetWindowText(IntPtr hwnd, StringBuilder text, int size);
    [DllImport("user32.dll")] private static extern uint GetWindowThreadProcessId(IntPtr hwnd, out uint pid);
    [DllImport("user32.dll")] public static extern bool IsWindowVisible(IntPtr hwnd);
    [DllImport("user32.dll")] public static extern bool IsWindowEnabled(IntPtr hwnd);
    [DllImport("user32.dll")] public static extern IntPtr GetWindow(IntPtr hwnd, uint command);
    [DllImport("user32.dll")] public static extern IntPtr GetAncestor(IntPtr hwnd, uint flags);
    [DllImport("user32.dll")] private static extern bool GetWindowRect(IntPtr hwnd, out Bounds rect);
    [StructLayout(LayoutKind.Sequential)] private struct Bounds { public int Left, Top, Right, Bottom; }
    [DllImport("user32.dll")] public static extern int GetWindowLong(IntPtr hwnd, int index);
    [DllImport("user32.dll", CharSet=CharSet.Unicode)] private static extern int GetClassName(IntPtr hwnd, StringBuilder text, int size);
    [DllImport("user32.dll")] public static extern bool PostMessage(IntPtr hwnd, uint message, IntPtr wparam, IntPtr lparam);
    [DllImport("user32.dll")] public static extern bool AllowSetForegroundWindow(uint pid);
    [DllImport("user32.dll")] public static extern bool SetForegroundWindow(IntPtr hwnd);
    [DllImport("user32.dll")] public static extern IntPtr GetForegroundWindow();
    public static string ClassName(IntPtr hwnd) { var text=new StringBuilder(256); GetClassName(hwnd,text,256); return text.ToString(); }
    public static IntPtr PropertiesButton(IntPtr parent) { IntPtr found=IntPtr.Zero;EnumChildWindows(parent,(hwnd,param)=>{
        var text=new StringBuilder(256);GetWindowText(hwnd,text,256);
        if(ClassName(hwnd)=="Button" && text.ToString().Replace("&","").StartsWith("Properties",StringComparison.OrdinalIgnoreCase)){found=hwnd;return false;}return true;},IntPtr.Zero);return found; }
    public static bool IsDialogSized(IntPtr hwnd) { Bounds r; return GetWindowRect(hwnd,out r) && r.Right-r.Left>100 && r.Bottom-r.Top>100; }
    public static IntPtr RootOwner(IntPtr hwnd) { for(int i=0;i<16;i++) { var owner=GetWindow(hwnd,4);if(owner==IntPtr.Zero)break;hwnd=owner; } return hwnd; }
    public static bool IsOwnedBy(IntPtr hwnd, IntPtr expected) { for(int i=0;hwnd!=IntPtr.Zero && i<16;i++,hwnd=GetWindow(hwnd,4)) if(hwnd==expected)return true;return false; }
    public static string Describe(IntPtr hwnd) { uint pid; Bounds r; GetWindowThreadProcessId(hwnd,out pid);GetWindowRect(hwnd,out r);
        return "pid="+pid+" hwnd="+hwnd+" owner="+GetWindow(hwnd,4)+" root="+GetAncestor(hwnd,3)+" size="+(r.Right-r.Left)+"x"+(r.Bottom-r.Top)+" class="+ClassName(hwnd); }
    public static IntPtr[] Windows(int pid) {
        var result=new List<IntPtr>();
        EnumWindows((hwnd,param)=>{uint actual; GetWindowThreadProcessId(hwnd,out actual);
            if ((pid==0 || actual==pid) && IsWindowVisible(hwnd)) result.Add(hwnd); return true;},IntPtr.Zero);
        return result.ToArray();
    }
}
'@
$root=Split-Path $PSScriptRoot -Parent
$testDirectory=Join-Path $root ('build\print-dialog-test-'+[guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Path $testDirectory -Force | Out-Null
$request=Join-Path $testDirectory 'request.json'
$output=Join-Path $testDirectory 'output.json'
$errors=Join-Path $testDirectory 'errors.txt'
$form=New-Object System.Windows.Forms.Form
$form.Text='Temporary printer dialog test'
$form.Size=New-Object System.Drawing.Size(480,320)
$form.ShowInTaskbar=$false
$child=$null
$report=[ordered]@{ok=$false;no_physical_printing=$true;printer=$PrinterName}
$observedHelper=New-Object 'System.Collections.Generic.HashSet[string]'
$observedHost=New-Object 'System.Collections.Generic.HashSet[string]'
try {
    $form.Show()
    [System.Windows.Forms.Application]::DoEvents()
    $null=[IowoDialogTest]::SetForegroundWindow($form.Handle)
    $images=@()
    if ($VirtualPdf) {
        if ($PrinterName -ne 'Microsoft Print to PDF') { throw 'Virtual tests require Microsoft Print to PDF.' }
        foreach ($number in @(1,2)) {
            $bitmap=New-Object System.Drawing.Bitmap(1000,1500)
            $drawing=[System.Drawing.Graphics]::FromImage($bitmap)
            try {
                $drawing.Clear([System.Drawing.Color]::White)
                $drawing.FillRectangle([System.Drawing.Brushes]::Navy,0,0,1000,35)
                $drawing.FillRectangle([System.Drawing.Brushes]::Green,0,1465,1000,35)
                $drawing.DrawRectangle([System.Drawing.Pens]::Red,0,0,999,1499)
                $path=Join-Path $testDirectory ('synthetic-'+$number+'.png')
                $bitmap.Save($path,[System.Drawing.Imaging.ImageFormat]::Png);$images+=$path
            } finally { $drawing.Dispose();$bitmap.Dispose() }
        }
    }
    @{title='Temporary dialog test';printer=$PrinterName;images=$images;
      width_mm=93;height_mm=141;paper_width_mm=100;paper_height_mm=148;
      offset_x_mm=-.5;offset_y_mm=-.5;owner_handle=$form.Handle.ToInt64();owner_pid=$PID} |
      ConvertTo-Json | Set-Content -LiteralPath $request -Encoding UTF8
    # Cancel/settings-only modes cannot reach PrintDocument.Print(). VirtualPdf
    # submits only synthetic images through the exact virtual-printer guard.
    $arguments=@('-NoProfile','-STA','-ExecutionPolicy','Bypass','-File',('"'+$HelperPath+'"'),'-RequestPath',('"'+$request+'"'))
    if ($VirtualPdf) { $arguments+=@('-TestPdfPath',('"'+(Join-Path $testDirectory 'output.pdf')+'"')) }
    elseif ($AcceptSettings) { $arguments+='-SettingsTestOnly' }
    else { $arguments+='-DialogTestOnly' }
    $child=Start-Process -FilePath powershell.exe -ArgumentList $arguments -WindowStyle Hidden -PassThru -RedirectStandardOutput $output -RedirectStandardError $errors
    $null=[IowoDialogTest]::AllowSetForegroundWindow($child.Id)
    $deadline=[DateTime]::UtcNow.AddSeconds(40)
    $printWindow=[IntPtr]::Zero
    while (-not $child.HasExited -and [DateTime]::UtcNow -lt $deadline) {
        [System.Windows.Forms.Application]::DoEvents()
        # Windows 11 may host its modern print window in PrintDialog.exe,
        # rather than in the helper process. Follow ownership, not class/PID.
        foreach ($window in [IowoDialogTest]::Windows(0)) {
            if ($window -ne $form.Handle -and [IowoDialogTest]::IsOwnedBy($window,$form.Handle) -and [IowoDialogTest]::IsDialogSized($window)) { $printWindow=$window;break }
        }
        foreach ($window in [IowoDialogTest]::Windows($child.Id)) { $null=$observedHelper.Add([IowoDialogTest]::Describe($window)) }
        $printHosts=@(Get-Process -Name PrintDialog -ErrorAction SilentlyContinue)
        foreach ($window in @($printHosts | ForEach-Object { [IowoDialogTest]::Windows($_.Id) })) { $null=$observedHost.Add([IowoDialogTest]::Describe($window)) }
        if ($printWindow -ne [IntPtr]::Zero) { break }
        Start-Sleep -Milliseconds 25
    }
    if ($printWindow -eq [IntPtr]::Zero) { throw ('Printer dialog did not open: '+(Get-Content -LiteralPath $output -Raw)+(Get-Content -LiteralPath $errors -Raw)) }
    if ($OpenProperties) {
        if (-not $AcceptSettings -and -not $VirtualPdf) { throw 'Properties tests require settings-only mode or Microsoft Print to PDF.' }
        $button=[IowoDialogTest]::PropertiesButton($printWindow)
        if ($button -eq [IntPtr]::Zero) { throw 'The native Properties button was not found.' }
        $null=[IowoDialogTest]::PostMessage($button,0xF5,[IntPtr]::Zero,[IntPtr]::Zero)
        $properties=[IntPtr]::Zero
        while ([DateTime]::UtcNow -lt $deadline) {
            [System.Windows.Forms.Application]::DoEvents()
            foreach($window in [IowoDialogTest]::Windows(0)) {
                if($window -ne $printWindow -and [IowoDialogTest]::IsOwnedBy($window,$printWindow) -and [IowoDialogTest]::ClassName($window) -eq '#32770' -and [IowoDialogTest]::IsDialogSized($window)) {$properties=$window;break}
            }
            if($properties -ne [IntPtr]::Zero){break};Start-Sleep -Milliseconds 25
        }
        if($properties -eq [IntPtr]::Zero){throw 'The printer Properties dialog did not open.'}
        $null=[IowoDialogTest]::PostMessage($properties,0x111,[IntPtr]1,[IntPtr]::Zero)
        while([IowoDialogTest]::IsWindowVisible($properties) -and [DateTime]::UtcNow -lt $deadline){[System.Windows.Forms.Application]::DoEvents();Start-Sleep -Milliseconds 25}
        if([IowoDialogTest]::IsWindowVisible($properties)){throw 'The printer Properties dialog did not accept OK.'}
        $report['properties_accepted']=$true
    }
    $anchor=[IowoDialogTest]::GetWindow($printWindow,4)
    if (-not [IowoDialogTest]::IsOwnedBy($printWindow,$form.Handle)) { throw 'The printer dialog is not owned by the Desktop window.' }
    $report['dialog_class']=[IowoDialogTest]::ClassName($printWindow)
    $report['owned_by_desktop']=$true
    if (-not [IowoDialogTest]::IsWindowEnabled($form.Handle)) { throw 'Printer settings disabled the main workspace.' }
    $report['workspace_enabled']=$true
    if (([IowoDialogTest]::GetWindowLong($anchor,-20) -band 8) -or ([IowoDialogTest]::GetWindowLong($printWindow,-20) -band 8)) { throw 'The printer dialog was made globally always-on-top.' }
    $report['no_global_topmost']=$true
    $focusExpected=[IowoDialogTest]::SetForegroundWindow($form.Handle)
    [System.Windows.Forms.Application]::DoEvents()
    $windows=[IowoDialogTest]::Windows(0)
    if ([Array]::IndexOf($windows,$printWindow) -ge [Array]::IndexOf($windows,$form.Handle)) { throw 'The printer dialog fell behind the main window.' }
    $report['stays_above_desktop']=$true
    # IDCANCEL on this verified native dialog performs cancellation only.
    if ([IowoDialogTest]::ClassName($printWindow) -ne '#32770') { throw 'Expected the standard native printer dialog.' }
    $command=if ($AcceptSettings -or $VirtualPdf) {1}else{2}
    $null=[IowoDialogTest]::PostMessage($printWindow,0x111,[IntPtr]$command,[IntPtr]::Zero)
    $deadline=[DateTime]::UtcNow.AddSeconds(15)
    while (-not $child.HasExited -and [DateTime]::UtcNow -lt $deadline) {
        [System.Windows.Forms.Application]::DoEvents();Start-Sleep -Milliseconds 25
    }
    if (-not $child.HasExited) { throw 'Cancel did not close the printer helper.' }
    $reply=Get-Content -LiteralPath $output -Raw | ConvertFrom-Json
    if (-not $reply.ok) { throw ('The print helper failed: '+$reply.error) }
    if ($AcceptSettings) {
        if (-not $reply.settings_test_only -or $reply.cancelled) { throw 'Accepted printer settings did not reach validation.' }
        if ($reply.layout.width_mm -ne 93 -or $reply.layout.height_mm -ne 141) { throw 'Accepted ID dimensions changed.' }
        $report['accepted_settings_validated']=$true
    } elseif ($VirtualPdf) {
        $pdf=Join-Path $testDirectory 'output.pdf'
        $deadline=[DateTime]::UtcNow.AddSeconds(15)
        while ((-not (Test-Path -LiteralPath $pdf) -or (Get-Item -LiteralPath $pdf).Length -lt 1000) -and [DateTime]::UtcNow -lt $deadline) { Start-Sleep -Milliseconds 100 }
        $pdfBytes=[IO.File]::ReadAllBytes($pdf)
        $pdfText=[Text.Encoding]::GetEncoding(28591).GetString($pdfBytes)
        $pages=[regex]::Matches($pdfText,'/Type\s*/Page\b').Count
        if ($pages -ne 2) { throw "Expected two virtual pages; found $pages." }
        $boxes=[regex]::Matches($pdfText,'/MediaBox\s*\[\s*0(?:\.0+)?\s+0(?:\.0+)?\s+([\d.]+)\s+([\d.]+)\s*\]')
        if (-not $boxes.Count) { throw 'The virtual PDF has no readable paper dimensions.' }
        foreach ($box in $boxes) {
            $width=[double]$box.Groups[1].Value*25.4/72;$height=[double]$box.Groups[2].Value*25.4/72
            if ([Math]::Abs($width-100) -gt .4 -or [Math]::Abs($height-148) -gt .4) { throw "Virtual output uses wrong paper: $width x $height mm." }
        }
        $report['two_pages_rendered']=$true;$report['paper_dimensions_verified']=$true;$report['pdf']=$pdf
    } else {
        if (-not $reply.cancelled -or -not $reply.dialog_test_only) { throw 'Cancellation was not confirmed.' }
        $report['cancelled_without_printing']=$true
    }
    $report['focus_details']=$reply
    $report['foreground_after']=[IowoDialogTest]::GetForegroundWindow().ToInt64()
    $report['expected_foreground']=$form.Handle.ToInt64()
    if (-not [IowoDialogTest]::IsWindowEnabled($form.Handle)) { throw 'The workspace remained disabled after cancellation.' }
    if ($focusExpected -and [IowoDialogTest]::GetForegroundWindow() -ne $form.Handle) { throw 'Focus did not return to the workspace.' }
    $report['focus_returned']=$focusExpected -and [IowoDialogTest]::GetForegroundWindow() -eq $form.Handle
    $report['ok']=$true
} catch {
    $report['error']=$_.Exception.Message
    throw
} finally {
    if ($child -and -not $child.HasExited) { $child.Kill();$child.WaitForExit() }
    $form.Dispose()
    $report['helper_windows']=@($observedHelper)
    $report['print_host_windows']=@($observedHost)
    $reportName=if($VirtualPdf){'virtual-print-validation.json'}elseif($AcceptSettings){'print-settings-validation.json'}else{'print-dialog-validation.json'}
    $report | ConvertTo-Json | Set-Content -LiteralPath (Join-Path $root ('build\'+$reportName)) -Encoding UTF8
}
$report | ConvertTo-Json -Compress
