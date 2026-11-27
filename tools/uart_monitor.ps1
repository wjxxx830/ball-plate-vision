# OpenMV -> ESP32 串口帧监视器（PC 端，无需安装 Python 包）
#
# 用法（PowerShell）：
#   .\tools\uart_monitor.ps1 -Port COM21
#   .\tools\uart_monitor.ps1 -Port COM21 -Baud 115200
#
# 帧格式：
#   $BPV,3,M,<seq>,<x_mm>,<y_mm>,<vx>,<vy>,<valid>,<fps>,<age_ms>,<ts_ms>*<xor>
#   vx/vy 单位 mm/s；speed=hypot(vx,vy)，dir=atan2(vy,vx) 角度
#
# 若用 USB-TTL 直接接 OpenMV 的 P4(TX)/P5(RX) 测试，把适配器的 RX 接 P4，
# GND 共地；不要接 5V。

param(
    [Parameter(Mandatory = $true)]
    [string]$Port,
    [int]$Baud = 115200
)

$ErrorActionPreference = "Stop"

$serial = New-Object System.IO.Ports.SerialPort(
    $Port,
    $Baud,
    [System.IO.Ports.Parity]::None,
    8,
    [System.IO.Ports.StopBits]::One
)
$serial.NewLine = "`n"
$serial.ReadTimeout = 1500
$serial.DtrEnable = $false
$serial.RtsEnable = $false

$good = 0
$bad = 0
$lastSecond = Get-Date
$secondFrames = 0

try {
    $serial.Open()
    Write-Host "listening on $Port @ $Baud 8N1, Ctrl+C to stop" -ForegroundColor Cyan

    while ($true) {
        try {
            $line = $serial.ReadLine()
        }
        catch [System.TimeoutException] {
            continue
        }

        $line = $line.Trim()
        if (-not $line.StartsWith('$')) {
            continue
        }

        $star = $line.LastIndexOf('*')
        if ($star -lt 0 -or $star + 3 -ne $line.Length) {
            $bad++
            continue
        }

        $body = $line.Substring(1, $star - 1)
        $expect = 0
        foreach ($ch in $body.ToCharArray()) {
            $expect = $expect -bxor ([int][char]$ch)
        }

        $given = 0
        $hex = $line.Substring($star + 1)
        if (-not [int]::TryParse(
                $hex,
                [System.Globalization.NumberStyles]::HexNumber,
                $null,
                [ref]$given)) {
            $bad++
            continue
        }
        if ($expect -ne $given) {
            $bad++
            Write-Host "checksum bad: $line" -ForegroundColor Red
            continue
        }

        $parts = $body.Split(',')
        if ($parts.Length -ne 12 -or $parts[0] -ne 'BPV') {
            $bad++
            continue
        }

        $good++
        $secondFrames++
        $now = Get-Date
        if (($now - $lastSecond).TotalMilliseconds -ge 1000) {
            $hz = $secondFrames * 1000.0 / ($now - $lastSecond).TotalMilliseconds
            Write-Host ("--- rx {0:F1} Hz, checksum ok/bad = {1}/{2} ---" -f $hz, $good, $bad) -ForegroundColor DarkGray
            $lastSecond = $now
            $secondFrames = 0
        }

        $valid = ($parts[8] -eq '1')
        $color = if ($valid) { 'Green' } else { 'Yellow' }
        $vx = [double]$parts[6]
        $vy = [double]$parts[7]
        $spd = [math]::Sqrt($vx * $vx + $vy * $vy)
        $dir = if ($spd -lt 0.05) { 0.0 } else { [math]::Atan2($vy, $vx) * 180.0 / [math]::PI }
        Write-Host ("seq={0,4}  x={1,7} mm  y={2,7} mm  vx={3,7} vy={4,7} mm/s  |v|={5,6} dir={6,6}deg  valid={7}  fps={8,5}  age={9,4} ms" -f `
                $parts[3], $parts[4], $parts[5], $parts[6], $parts[7], `
                ([math]::Round($spd, 1)), ([math]::Round($dir, 1)), `
                $parts[8], $parts[9], $parts[10]) -ForegroundColor $color
    }
}
finally {
    if ($serial.IsOpen) {
        $serial.Close()
    }
    Write-Host "closed; good=$good bad=$bad"
}
