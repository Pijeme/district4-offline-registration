$ErrorActionPreference='Stop'
Add-Type -AssemblyName System.Drawing
$root=Split-Path $PSScriptRoot -Parent
$directory=Join-Path $root ('build\restored-print-test-'+[guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Path $directory | Out-Null
$paths=@()
foreach($number in @(1,2)) {
    $bitmap=New-Object System.Drawing.Bitmap(1000,1500)
    $drawing=[System.Drawing.Graphics]::FromImage($bitmap)
    try {
        $drawing.Clear([System.Drawing.Color]::White)
        $drawing.FillRectangle([System.Drawing.Brushes]::Navy,0,0,1000,40)
        $drawing.FillRectangle([System.Drawing.Brushes]::Green,0,1460,1000,40)
        $drawing.DrawRectangle([System.Drawing.Pens]::Red,0,0,999,1499)
        $path=Join-Path $directory ('synthetic-'+$number+'.png')
        $bitmap.Save($path,[System.Drawing.Imaging.ImageFormat]::Png);$paths+=$path
    } finally {$drawing.Dispose();$bitmap.Dispose()}
}
$request=Join-Path $directory 'request.json';$pdf=Join-Path $directory 'output.pdf'
@{printer='Microsoft Print to PDF';title='Synthetic ID print test';images=$paths;
  width_mm=93;height_mm=141;paper_width_mm=100;paper_height_mm=148;offset_x_mm=-.5;offset_y_mm=-.5} |
  ConvertTo-Json | Set-Content -LiteralPath $request -Encoding UTF8
$output=& powershell.exe -NoProfile -STA -ExecutionPolicy Bypass -File (Join-Path $root 'windows_print.ps1') -RequestPath $request -VirtualPdfTest $pdf
$reply=$output | ConvertFrom-Json
if(-not $reply.ok){throw $reply.error}
$deadline=[DateTime]::UtcNow.AddSeconds(15)
while((-not (Test-Path -LiteralPath $pdf) -or (Get-Item -LiteralPath $pdf).Length -lt 1000) -and [DateTime]::UtcNow -lt $deadline){Start-Sleep -Milliseconds 100}
$text=[Text.Encoding]::GetEncoding(28591).GetString([IO.File]::ReadAllBytes($pdf))
$pages=[regex]::Matches($text,'/Type\s*/Page\b').Count
if($pages -ne 2){throw "Expected two virtual pages; found $pages."}
$boxes=[regex]::Matches($text,'/MediaBox\s*\[\s*0(?:\.0+)?\s+0(?:\.0+)?\s+([\d.]+)\s+([\d.]+)\s*\]')
if(-not $boxes.Count){throw 'PDF paper dimensions are missing.'}
foreach($box in $boxes){
    $width=[double]$box.Groups[1].Value*25.4/72;$height=[double]$box.Groups[2].Value*25.4/72
    if([Math]::Abs($width-100) -gt .4 -or [Math]::Abs($height-148) -gt .4){throw "Unexpected PDF paper: $width x $height mm."}
}
$report=[ordered]@{ok=$true;no_physical_printing=$true;pages=$pages;paper_dimensions_verified=$true;pdf=$pdf}
$report | ConvertTo-Json | Set-Content -LiteralPath (Join-Path $root 'build\restored-virtual-print-validation.json') -Encoding UTF8
$report | ConvertTo-Json -Compress
