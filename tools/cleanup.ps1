# -*- coding: utf-8 -*-
<#
.SYNOPSIS
    清理项目里没用到的文件。

.DESCRIPTION
    分两档：
      1. 默认：确定无用的（调试残留、旧备份、可再生成的图、Python 缓存）
      2. -WithChess：再删 calib\chess 里 13 MB 的棋盘格原始图
         （内参已经算好存在 intrinsics.json / intrinsics_320x240.json 里，
           只有要"重标内参"时才需要这些原图）

    06/07 两个历史采集脚本已于 2026-11-27 直接删除，不再出现在清单里。

.EXAMPLE
    .\tools\cleanup.ps1 -DryRun          # 只列出，不删
    .\tools\cleanup.ps1                  # 删第 1 档
    .\tools\cleanup.ps1 -WithChess       # 加删棋盘格原图
#>
param(
    [switch]$DryRun,
    [switch]$WithChess
)

$ErrorActionPreference = "Stop"
$root = Split-Path $PSScriptRoot -Parent

if (-not (Test-Path (Join-Path $root "openmv"))) {
    Write-Host "看起来不是项目根目录: $root" -ForegroundColor Red
    exit 1
}

$targets = New-Object System.Collections.ArrayList

function Add-Target($path, $why) {
    [void]$targets.Add([pscustomobject]@{ Path = $path; Why = $why })
}

# ---- 第 1 档：确定无用 ----
Add-Target (Join-Path $root "calib\_wtest.txt")                     "调试残留（内容 write-probe）"
Add-Target (Join-Path $root "openmv\lib\ball_config.py.bak")        "旧备份（下次标定会自动重建）"
Add-Target (Join-Path $root "openmv\lib\ball_config.py.bak-vga640") "VGA 时代旧备份"
Add-Target (Join-Path $root "calib\undistort")                      "去畸变对比图，可再生成"
Add-Target (Join-Path $root "calib\intrinsics_640x480.json")        "640 内参历史记录（当前用 320）"
Add-Target (Join-Path $root "openmv\lib\__pycache__")               "Python 缓存，可再生成"
Add-Target (Join-Path $root "tools\__pycache__")                    "Python 缓存，可再生成"

# ---- 第 2 档：棋盘格原图 ----
if ($WithChess) {
    Add-Target (Join-Path $root "calib\chess") "棋盘格原图（13 MB），只在重标内参时需要"
}

$rootFull = [System.IO.Path]::GetFullPath($root).TrimEnd('\') + '\'
$freed = 0
$deleted = 0
$failed = 0

foreach ($t in $targets) {
    $full = [System.IO.Path]::GetFullPath($t.Path)
    if (-not $full.StartsWith($rootFull, [System.StringComparison]::OrdinalIgnoreCase)) {
        Write-Host ("跳过（不在项目内）: {0}" -f $full) -ForegroundColor Red
        continue
    }
    if (-not (Test-Path -LiteralPath $full)) { continue }

    $item = Get-Item -LiteralPath $full -Force
    if ($item.PSIsContainer) {
        $size = (Get-ChildItem -LiteralPath $full -Recurse -File -ErrorAction SilentlyContinue |
                 Measure-Object Length -Sum).Sum
    } else {
        $size = $item.Length
    }
    if (-not $size) { $size = 0 }

    if ($DryRun) {
        Write-Host ("[将删除] {0,-34} {1,8:N1} KB  {2}" -f $item.Name, ($size / 1KB), $t.Why) -ForegroundColor Yellow
    } else {
        try {
            Remove-Item -LiteralPath $full -Recurse -Force -ErrorAction Stop
            Write-Host ("[已删除] {0,-34} {1,8:N1} KB  {2}" -f $item.Name, ($size / 1KB), $t.Why) -ForegroundColor Green
            $freed += $size
            $deleted++
        } catch {
            Write-Host ("[失败]   {0,-34} {1}" -f $item.Name, $_.Exception.Message) -ForegroundColor Red
            $failed++
        }
    }
}

Write-Host ""
if ($DryRun) {
    Write-Host "dry-run 结束，没有删除任何文件。去掉 -DryRun 才会真删。" -ForegroundColor Cyan
} else {
    Write-Host ("删除 {0} 项，释放 {1:N1} MB，失败 {2} 项" -f $deleted, ($freed / 1MB), $failed) -ForegroundColor Cyan
    if ($failed -gt 0) {
        Write-Host "有失败项：多半是摄像头/IDE 正在占用文件，或权限不足。关掉 IDE 再试。" -ForegroundColor Yellow
    }
}
