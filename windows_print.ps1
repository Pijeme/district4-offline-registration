param([Parameter(Mandatory=$true)][string]$RequestPath)
$ErrorActionPreference='Stop'
$OutputEncoding=[Console]::OutputEncoding=New-Object System.Text.UTF8Encoding($false)
Add-Type -AssemblyName System.Windows.Forms
Add-Type -AssemblyName System.Drawing
$document=$null
$dialog=$null
try {
    $job=Get-Content -LiteralPath $RequestPath -Raw -Encoding UTF8 | ConvertFrom-Json
    $document=New-Object System.Drawing.Printing.PrintDocument
    $document.DocumentName=$job.title
    $document.PrinterSettings.PrinterName=$job.printer
    if (-not $document.PrinterSettings.IsValid) { throw 'The selected printer is unavailable.' }
    $document.PrintController=New-Object System.Drawing.Printing.StandardPrintController
    $widthMm=[double]$job.width_mm
    $heightMm=[double]$job.height_mm
    if ($widthMm -le 0 -or $widthMm -gt 300 -or $heightMm -le 0 -or $heightMm -gt 300) { throw 'Invalid ID paper dimensions.' }
    # PaperSize uses whole hundredths of an inch. Round the paper upwards so it
    # cannot clip the artwork, whose physical bounds below remain exact.
    $paperWidth=[int][Math]::Ceiling($widthMm/25.4*100)
    $paperHeight=[int][Math]::Ceiling($heightMm/25.4*100)
    $document.DefaultPageSettings.PaperSize=New-Object System.Drawing.Printing.PaperSize("ID $widthMm x $heightMm mm",$paperWidth,$paperHeight)
    $document.DefaultPageSettings.Margins=New-Object System.Drawing.Printing.Margins(0,0,0,0)
    $document.DefaultPageSettings.Landscape=$false
    $dialog=New-Object System.Windows.Forms.PrintDialog
    $dialog.Document=$document
    $dialog.UseEXDialog=$true
    $dialog.AllowSomePages=$false
    $dialog.AllowSelection=$false
    $dialog.AllowPrintToFile=$false
    if ($dialog.ShowDialog() -ne [System.Windows.Forms.DialogResult]::OK) {
        @{ok=$true;cancelled=$true;printer=$document.PrinterSettings.PrinterName} | ConvertTo-Json -Compress
        exit
    }
    $script:pageIndex=0
    $document.add_PrintPage({
        param($sender,$page)
        $picture=[System.Drawing.Image]::FromFile($job.images[$script:pageIndex])
        try {
            # Absolute physical size; keep the existing ID artwork and aspect ratio.
            $page.Graphics.TranslateTransform(-$page.PageSettings.HardMarginX,-$page.PageSettings.HardMarginY)
            $bounds=New-Object System.Drawing.RectangleF(0,0,($widthMm/25.4*100),($heightMm/25.4*100))
            $page.Graphics.DrawImage($picture,$bounds)
        } finally { $picture.Dispose() }
        $script:pageIndex++
        $page.HasMorePages=$script:pageIndex -lt $job.images.Count
    })
    $document.Print()
    @{ok=$true;printer=$document.PrinterSettings.PrinterName} | ConvertTo-Json -Compress
} catch {
    @{ok=$false;printer=if($document){$document.PrinterSettings.PrinterName}else{''};error=$_.Exception.Message} | ConvertTo-Json -Compress
} finally {
    if ($dialog) { $dialog.Dispose() }
    if ($document) { $document.Dispose() }
}
