param([Parameter(Mandatory=$true)][string]$RequestPath,[switch]$LayoutOnly,[switch]$DriverCheckOnly,[string]$VirtualPdfTest='',[switch]$DialogTestOnly,[switch]$SettingsTestOnly,[string]$TestPdfPath='')
$ErrorActionPreference='Stop'
$OutputEncoding=[Console]::OutputEncoding=New-Object System.Text.UTF8Encoding($false)
Add-Type -AssemblyName System.Windows.Forms
Add-Type -AssemblyName System.Drawing

function Get-IdPrintLayout($Job,[double]$ActualWidth,[double]$ActualHeight,[System.Drawing.RectangleF]$PrintableArea,[bool]$Landscape) {
    $idWidth=[double]$Job.width_mm
    $idHeight=[double]$Job.height_mm
    $paperWidth=[double]$Job.paper_width_mm
    $paperHeight=[double]$Job.paper_height_mm
    $offsetX=[double]$Job.offset_x_mm
    $offsetY=[double]$Job.offset_y_mm
    foreach ($number in @($offsetX,$offsetY)) {
        if ([double]::IsNaN($number) -or [double]::IsInfinity($number) -or [Math]::Abs($number) -gt 1000) {
            throw 'Invalid print-position adjustment. No IDs were submitted.'
        }
    }
    foreach ($number in @($idWidth,$idHeight,$paperWidth,$paperHeight,$ActualWidth,$ActualHeight)) {
        if ([double]::IsNaN($number) -or [double]::IsInfinity($number) -or $number -le 0 -or $number -gt 1000) {
            throw 'The printer returned invalid paper or ID dimensions. No IDs were submitted.'
        }
    }
    if ($Landscape) { throw 'Select Portrait orientation before printing. No IDs were submitted.' }
    # Windows reports paper in whole hundredths of an inch. Allow its rounding,
    # but reject a different sheet size instead of cropping or scaling the ID.
    if ([Math]::Abs($ActualWidth-$paperWidth) -gt 0.4 -or [Math]::Abs($ActualHeight-$paperHeight) -gt 0.4) {
        throw "Select $paperWidth x $paperHeight mm paper in the printer properties (User Defined if needed). The driver reports $([Math]::Round($ActualWidth,2)) x $([Math]::Round($ActualHeight,2)) mm. No IDs were submitted."
    }
    $left=($paperWidth-$idWidth)/2+$offsetX
    $top=($paperHeight-$idHeight)/2+$offsetY
    foreach ($number in @($PrintableArea.X,$PrintableArea.Y,$PrintableArea.Width,$PrintableArea.Height)) {
        if ([double]::IsNaN($number) -or [double]::IsInfinity($number) -or $number -lt 0) {
            throw 'The printer returned invalid printable margins. No IDs were submitted.'
        }
    }
    if ($PrintableArea.Width -le 0 -or $PrintableArea.Height -le 0 -or $left -lt 0 -or $top -lt 0) {
        throw 'The selected sheet has no usable area for this ID. No IDs were submitted.'
    }
    $tolerance=0.02
    if ($left -lt $PrintableArea.Left-$tolerance -or $top -lt $PrintableArea.Top-$tolerance -or
        $left+$idWidth -gt $PrintableArea.Right+$tolerance -or $top+$idHeight -gt $PrintableArea.Bottom+$tolerance) {
        throw "The printer margins would crop the $idWidth x $idHeight mm ID on $paperWidth x $paperHeight mm paper. Check paper size and printable margins. No IDs were submitted."
    }
    return [pscustomobject]@{x_mm=$left;y_mm=$top;width_mm=$idWidth;height_mm=$idHeight;paper_width_mm=$paperWidth;paper_height_mm=$paperHeight}
}

$script:paperDefinitions=@{}
function Set-IdPaper([System.Drawing.Printing.PageSettings]$Settings,[System.Drawing.Printing.PrinterSettings]$Printer,[int]$Width,[int]$Height) {
    $key=$Printer.PrinterName+'|'+$Width+'x'+$Height
    if (-not $script:paperDefinitions.ContainsKey($key)) {
        $forms=@($Printer.PaperSizes)
        # Prefer the driver's exact stock form (e.g. Epson's native 100x148
        # identifier), rather than inventing an unsupported custom-paper ID.
        $matched=$forms | Where-Object { [Math]::Abs($_.Width-$Width) -le 1 -and [Math]::Abs($_.Height-$Height) -le 1 } | Select-Object -First 1
        if ($matched) { $definition=@{name=$matched.PaperName;kind=$matched.RawKind;width=$matched.Width;height=$matched.Height} }
        else {
            $kind=if($forms | Where-Object { $_.RawKind -eq 256 }){256}else{0}
            $definition=@{name='ID paper';kind=$kind;width=$Width;height=$Height}
        }
        $script:paperDefinitions[$key]=$definition
    }
    $definition=$script:paperDefinitions[$key]
    $paper=New-Object System.Drawing.Printing.PaperSize($definition.name,$definition.width,$definition.height)
    $paper.RawKind=$definition.kind
    # Reassert only this document's fixed sheet after the legacy dialog returns;
    # keep printer resolution, media type, color and other selected driver data.
    $Settings.PaperSize=$paper
}


function Show-IdPrinterDialog($Dialog,$Job) {
    if (-not $Job.owner_handle -or -not $Job.owner_pid) { return $Dialog.ShowDialog() }
    Add-Type -ReferencedAssemblies System.Windows.Forms,System.Drawing -TypeDefinition @'
using System;
using System.Drawing;
using System.Runtime.InteropServices;
using System.Windows.Forms;
public sealed class IowoPrintWindow : IWin32Window {
    public IntPtr Handle { get; private set; }
    private uint processId;
    [DllImport("user32.dll")] private static extern bool IsWindow(IntPtr hwnd);
    [DllImport("user32.dll")] private static extern uint GetWindowThreadProcessId(IntPtr hwnd, out uint pid);
    [DllImport("user32.dll")] private static extern bool GetWindowRect(IntPtr hwnd, out Bounds rect);
    [DllImport("user32.dll")] public static extern bool SetForegroundWindow(IntPtr hwnd);
    [DllImport("user32.dll")] private static extern IntPtr GetForegroundWindow();
    [DllImport("user32.dll")] private static extern IntPtr GetWindow(IntPtr hwnd, uint command);
    [StructLayout(LayoutKind.Sequential)] private struct Bounds { public int Left, Top, Right, Bottom; }
    public IowoPrintWindow(long handle, uint pid) {
        Handle = new IntPtr(handle); processId = pid;
        if (!IsLive) throw new InvalidOperationException("Reopen the Desktop software before printing.");
    }
    public bool IsLive {
        get { uint actual; return processId != 0 && IsWindow(Handle) && GetWindowThreadProcessId(Handle, out actual) != 0 && actual == processId; }
    }
    public Point Center {
        get { Bounds rect; if (!GetWindowRect(Handle, out rect)) throw new InvalidOperationException("The Desktop window is no longer available.");
              return new Point(rect.Left + (rect.Right-rect.Left)/2, rect.Top + (rect.Bottom-rect.Top)/2); }
    }
    public bool OwnsForeground { get {
        IntPtr current=GetForegroundWindow();
        for (int i=0; current!=IntPtr.Zero && i<16; i++, current=GetWindow(current,4)) if (current==Handle) return true;
        return false;
    } }
    public IntPtr Foreground { get { return GetForegroundWindow(); } }
}
'@
    $appWindow=New-Object IowoPrintWindow([long]$Job.owner_handle,[uint32]$Job.owner_pid)
    # Only this helper's anchor becomes modal. The desktop remains usable, and
    # the owner chain keeps printer settings above it without global TopMost.
    $anchor=New-Object System.Windows.Forms.Form
    try {
        $anchor.Text='IOWO printer dialog owner'
        $anchor.ShowInTaskbar=$false
        $anchor.FormBorderStyle=[System.Windows.Forms.FormBorderStyle]::None
        $anchor.StartPosition=[System.Windows.Forms.FormStartPosition]::Manual
        $anchor.Size=New-Object System.Drawing.Size(1,1)
        $anchor.Location=$appWindow.Center
        # Use the in-process Windows dialog: the Windows 11 external print host
        # can ignore ownership and place its window behind the desktop.
        $Dialog.UseEXDialog=$false
        $anchor.Show($appWindow)
        $anchor.Activate()
        $null=[IowoPrintWindow]::SetForegroundWindow($anchor.Handle)
        return $Dialog.ShowDialog($anchor)
    } finally {
        $returnFocus=$appWindow.IsLive -and ($appWindow.OwnsForeground -or $appWindow.Foreground -eq [IntPtr]::Zero)
        $anchor.Dispose()
        if ($returnFocus) { $null=[IowoPrintWindow]::SetForegroundWindow($appWindow.Handle) }
    }
}

function Convert-DeviceLayout($Job,$Caps,[bool]$Landscape) {
    if ($Caps.dpi_x -le 0 -or $Caps.dpi_y -le 0) { throw 'The printer returned invalid resolution. No IDs were submitted.' }
    $xScale=25.4/[double]$Caps.dpi_x
    $yScale=25.4/[double]$Caps.dpi_y
    $area=New-Object System.Drawing.RectangleF(($Caps.offset_x*$xScale),($Caps.offset_y*$yScale),($Caps.printable_width*$xScale),($Caps.printable_height*$yScale))
    $layout=Get-IdPrintLayout $Job ($Caps.paper_width*$xScale) ($Caps.paper_height*$yScale) $area $Landscape
    # Use the device's precise pixel offsets, rather than PageSettings.HardMargin
    # which may be rounded differently by the driver.
    $layout | Add-Member -NotePropertyName origin_x_mm -NotePropertyValue ($Caps.offset_x*$xScale)
    $layout | Add-Member -NotePropertyName origin_y_mm -NotePropertyValue ($Caps.offset_y*$yScale)
    return $layout
}

function Get-GraphicsLayout($Job,[System.Drawing.Graphics]$Graphics,[bool]$Landscape) {
    $hdc=$Graphics.GetHdc()
    try {
        $caps=@{}
        $indices=@{dpi_x=88;dpi_y=90;paper_width=110;paper_height=111;offset_x=112;offset_y=113;printable_width=8;printable_height=10}
        foreach ($name in $indices.Keys) { $caps[$name]=[IowoPrinterDevice]::GetDeviceCaps($hdc,$indices[$name]) }
    } finally { $Graphics.ReleaseHdc($hdc) }
    return Convert-DeviceLayout $Job $caps $Landscape
}

function Get-DriverLayout($Job,[System.Drawing.Printing.PrinterSettings]$Printer,[System.Drawing.Printing.PageSettings]$Settings) {
    # A managed custom PaperSize can say 100 x 148 while the driver's DC still
    # uses A4. Read the accepted device geometry without submitting a print job.
    # On .NET Framework the (PageSettings, bool) overload measures the printer's
    # defaults, ignoring the passed page. The one-argument overload applies it.
    $graphics=$Printer.CreateMeasurementGraphics($Settings)
    try { return Get-GraphicsLayout $Job $graphics $Settings.Landscape }
    finally { $graphics.Dispose() }
}

$document=$null
$dialog=$null
try {
    $job=Get-Content -LiteralPath $RequestPath -Raw -Encoding UTF8 | ConvertFrom-Json
    if ($LayoutOnly) {
        # Exercise the same layout function with synthetic driver geometry.
        # This mode never constructs a print document, dialog, or spooler job.
        if ($null -ne $job.test_device_caps) {
            $layout=Convert-DeviceLayout $job $job.test_device_caps ([bool]$job.test_landscape)
        } else {
            $area=New-Object System.Drawing.RectangleF($job.test_printable_x_mm,$job.test_printable_y_mm,$job.test_printable_width_mm,$job.test_printable_height_mm)
            $layout=Get-IdPrintLayout $job $job.test_paper_width_mm $job.test_paper_height_mm $area ([bool]$job.test_landscape)
        }
        @{ok=$true;layout=$layout} | ConvertTo-Json -Depth 4 -Compress
        exit
    }
    Add-Type 'public static class IowoPrinterDevice { [System.Runtime.InteropServices.DllImport("gdi32.dll")] public static extern int GetDeviceCaps(System.IntPtr hdc, int index); }'
    $document=New-Object System.Drawing.Printing.PrintDocument
    $document.DocumentName=$job.title
    $document.PrinterSettings.PrinterName=$job.printer
    if (-not $document.PrinterSettings.IsValid) { throw 'The selected printer is unavailable.' }
    $document.PrintController=New-Object System.Drawing.Printing.StandardPrintController
    $paperWidthMm=[double]$job.paper_width_mm
    $paperHeightMm=[double]$job.paper_height_mm
    if ($paperWidthMm -le 0 -or $paperWidthMm -gt 1000 -or $paperHeightMm -le 0 -or $paperHeightMm -gt 1000) { throw 'Invalid paper dimensions.' }
    $paperWidth=[int][Math]::Ceiling($paperWidthMm/25.4*100)
    $paperHeight=[int][Math]::Ceiling($paperHeightMm/25.4*100)
    Set-IdPaper $document.DefaultPageSettings $document.PrinterSettings $paperWidth $paperHeight
    $borderX=($paperWidthMm-[double]$job.width_mm)/2
    $borderY=($paperHeightMm-[double]$job.height_mm)/2
    $leftMargin=[int][Math]::Round(($borderX+[double]$job.offset_x_mm)/25.4*100)
    $rightMargin=[int][Math]::Round(($borderX-[double]$job.offset_x_mm)/25.4*100)
    $topMargin=[int][Math]::Round(($borderY+[double]$job.offset_y_mm)/25.4*100)
    $bottomMargin=[int][Math]::Round(($borderY-[double]$job.offset_y_mm)/25.4*100)
    $document.DefaultPageSettings.Margins=New-Object System.Drawing.Printing.Margins($leftMargin,$rightMargin,$topMargin,$bottomMargin)
    $document.OriginAtMargins=$false
    $document.DefaultPageSettings.Landscape=$false
    $document.PrinterSettings.DefaultPageSettings.PaperSize=$document.DefaultPageSettings.PaperSize
    if ($DriverCheckOnly) {
        $layout=Get-DriverLayout $job $document.PrinterSettings $document.DefaultPageSettings
        @{ok=$true;layout=$layout} | ConvertTo-Json -Depth 4 -Compress
        exit
    }
    $dialog=New-Object System.Windows.Forms.PrintDialog
    $dialog.Document=$document
    $dialog.UseEXDialog=$true
    $dialog.AllowSomePages=$false
    $dialog.AllowSelection=$false
    $dialog.AllowPrintToFile=$false
    if ($VirtualPdfTest) {
        $directory=[IO.Path]::GetDirectoryName([IO.Path]::GetFullPath($RequestPath))+[IO.Path]::DirectorySeparatorChar
        $pdf=[IO.Path]::GetFullPath($VirtualPdfTest)
        if ($document.PrinterSettings.PrinterName -ne 'Microsoft Print to PDF' -or -not $pdf.StartsWith($directory,[StringComparison]::OrdinalIgnoreCase) -or [IO.Path]::GetExtension($pdf) -ne '.pdf' -or (Test-Path -LiteralPath $pdf)) {
            throw 'Virtual tests require Microsoft Print to PDF and a new PDF beside the temporary request.'
        }
        $document.PrinterSettings.PrintToFile=$true
        $document.PrinterSettings.PrintFileName=$pdf
    } else {
        $dialogResult=Show-IdPrinterDialog $dialog $job
        if ($DialogTestOnly -or $dialogResult -ne [System.Windows.Forms.DialogResult]::OK) {
            @{ok=$true;cancelled=$true;dialog_test_only=[bool]$DialogTestOnly;printer=$document.PrinterSettings.PrinterName} | ConvertTo-Json -Compress
            exit
        }
    }
    if ($TestPdfPath) {
        $directory=[IO.Path]::GetDirectoryName([IO.Path]::GetFullPath($RequestPath))+[IO.Path]::DirectorySeparatorChar
        $pdf=[IO.Path]::GetFullPath($TestPdfPath)
        if ($document.PrinterSettings.PrinterName -ne 'Microsoft Print to PDF' -or -not $pdf.StartsWith($directory,[StringComparison]::OrdinalIgnoreCase) -or [IO.Path]::GetExtension($pdf) -ne '.pdf' -or (Test-Path -LiteralPath $pdf)) {
            throw 'Virtual tests require Microsoft Print to PDF and a new PDF beside the temporary request.'
        }
        $document.PrinterSettings.PrintToFile=$true
        $document.PrinterSettings.PrintFileName=$pdf
    }
    # Validate after the operator chooses paper and printer, before Print() can
    # submit even a first page. Validate the actual per-page settings again below.
    Set-IdPaper $document.DefaultPageSettings $document.PrinterSettings $paperWidth $paperHeight
    $document.PrinterSettings.DefaultPageSettings.PaperSize=$document.DefaultPageSettings.PaperSize
    $layout=Get-DriverLayout $job $document.PrinterSettings $document.DefaultPageSettings
    if ($SettingsTestOnly) {
        @{ok=$true;settings_test_only=$true;printer=$document.PrinterSettings.PrinterName;layout=$layout} | ConvertTo-Json -Depth 4 -Compress
        exit
    }
    $script:pageIndex=0
    $script:printError=''
    $document.add_PrintPage({
        param($sender,$page)
        $picture=$null
        try {
            $layout=Get-GraphicsLayout $job $page.Graphics $page.PageSettings.Landscape
            $picture=[System.Drawing.Image]::FromFile($job.images[$script:pageIndex])
            # OriginAtMargins=false places the Graphics origin at the printer's
            # printable corner. Convert desired sheet coordinates to that origin.
            $page.Graphics.PageUnit=[System.Drawing.GraphicsUnit]::Millimeter
            $page.Graphics.PageScale=1
            $x=$layout.x_mm-$layout.origin_x_mm
            $y=$layout.y_mm-$layout.origin_y_mm
            $bounds=New-Object System.Drawing.RectangleF($x,$y,$layout.width_mm,$layout.height_mm)
            $page.Graphics.DrawImage($picture,$bounds)
        } catch {
            $script:printError=$_.Exception.Message.Replace('No IDs were submitted.','Printing stopped. Confirm only the IDs that physically printed.')
            $page.Cancel=$true
        } finally { if ($picture) { $picture.Dispose() } }
        $script:pageIndex++
        $page.HasMorePages=$script:pageIndex -lt $job.images.Count
    })
    $document.Print()
    if ($script:printError) { throw $script:printError }
    @{ok=$true;printer=$document.PrinterSettings.PrinterName} | ConvertTo-Json -Compress
} catch {
    @{ok=$false;printer=if($document){$document.PrinterSettings.PrinterName}else{''};error=$_.Exception.Message} | ConvertTo-Json -Compress
} finally {
    if ($dialog) { $dialog.Dispose() }
    if ($document) { $document.Dispose() }
}
