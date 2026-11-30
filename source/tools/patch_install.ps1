# Rebuilds the full Daylock mod (pak99_dir.vpk, ~1.6 GB) from this small download plus your own Deadlock map
# files, so you don't have to download the ~1 GB that is identical to what you already have.
# Reads your game files, then either
#   1 (default) writes {ZIP}.zip next to this script - add it in Deadlock Mod Manager (Add Local Mod), or
#   2 copies the mod into the game's addons folder directly (manual install, no mod manager).
# -Mode dmm | addons skips the question.
param([ValidateSet('ask', 'dmm', 'addons')][string]$Mode = 'ask')
$ErrorActionPreference = 'Stop'
$here = Split-Path -Parent $MyInvocation.MyCommand.Path

function Fail($msg) { Write-Host ''; Write-Host $msg -ForegroundColor Red; exit 1 }

function Test-GameDir($d) { $d -and (Test-Path -LiteralPath (Join-Path $d 'game\citadel\gameinfo.gi')) }

# In every Steam library: the folder name from Steam's appmanifest_1422450.acf (installdir), then the known names
# (older installs use "Project8Staging" instead of "Deadlock").
function Find-DeadlockIn([string[]]$libs) {
  foreach ($lib in $libs) {
    $names = @()
    $acf = Join-Path $lib 'steamapps\appmanifest_1422450.acf'
    if (Test-Path -LiteralPath $acf) { $names += [regex]::Matches((Get-Content -LiteralPath $acf -Raw), '"installdir"\s+"([^"]+)"') | ForEach-Object { $_.Groups[1].Value } }
    foreach ($n in $names + 'Deadlock', 'Project8Staging') {
      $d = Join-Path $lib "steamapps\common\$n"
      if (Test-GameDir $d) { return $d }
    }
  }
  $null
}

function Get-SteamLibraries {
  $libs = @()
  $steam = (Get-ItemProperty 'HKCU:\Software\Valve\Steam' -Name SteamPath -ErrorAction SilentlyContinue).SteamPath
  if ($steam) { $libs += [IO.Path]::GetFullPath($steam) }
  $steam64 = (Get-ItemProperty 'HKLM:\SOFTWARE\WOW6432Node\Valve\Steam' -Name InstallPath -ErrorAction SilentlyContinue).InstallPath
  if ($steam64) { $libs += $steam64 }
  $libs += 'C:\Program Files (x86)\Steam'
  $all = @()
  foreach ($s in $libs) {
    $all += $s
    $vdf = Join-Path $s 'steamapps\libraryfolders.vdf'
    if (Test-Path -LiteralPath $vdf) {
      $all += [regex]::Matches((Get-Content -LiteralPath $vdf -Raw), '"path"\s+"([^"]+)"') | ForEach-Object { $_.Groups[1].Value -replace '\\\\', '\' }
    }
  }
  $all | Select-Object -Unique
}

function Get-DeadlockDir {
  if (Test-GameDir $env:DEADLOCK_DIR) { return $env:DEADLOCK_DIR }
  $d = Find-DeadlockIn (Get-SteamLibraries)
  if ($d) { return $d }
  # not found automatically: ask (Steam > Deadlock > Manage > Browse local files shows the folder)
  Write-Host ''
  Write-Host 'Could not find Deadlock automatically.' -ForegroundColor Yellow
  Write-Host 'In Steam: right-click Deadlock > Manage > Browse local files. Drag that folder into this window'
  Write-Host '(or paste its path) and press Enter:'
  $p = (Read-Host).Trim().Trim('"')
  if (Test-GameDir $p) { return $p }
  if (Test-GameDir (Split-Path $p -Parent)) { return (Split-Path $p -Parent) }
  Fail "That folder has no game\citadel\gameinfo.gi - it isn't the Deadlock folder. Run the installer again."
}

function Get-HeadMd5($path, [int64]$len) {
  $f = [IO.File]::OpenRead($path)
  try {
    $buf = New-Object byte[] $len
    $got = 0
    while ($got -lt $len) { $n = $f.Read($buf, $got, $len - $got); if ($n -le 0) { break }; $got += $n }
    $md5 = [Security.Cryptography.MD5]::Create()
    ($md5.ComputeHash($buf, 0, $got) | ForEach-Object { $_.ToString('x2') }) -join ''
  } finally { $f.Dispose() }
}

$recipe = Get-Content (Join-Path $here 'recipe.json') -Raw | ConvertFrom-Json
$patchPath = Join-Path $here 'patch.bin'
if (-not (Test-Path $patchPath)) { Fail 'patch.bin is missing - extract the whole zip into a folder first, then run the installer from there.' }
Write-Host "$($recipe.name) $($recipe.version)" -ForegroundColor Cyan

$game = Get-DeadlockDir
$maps = Join-Path $game 'game\citadel\maps'
Write-Host "Deadlock: $game"

# your map files must be the exact versions this build was made for
foreach ($m in $recipe.stock.PSObject.Properties) {
  $p = Join-Path $maps "$($m.Name).vpk"
  if (-not (Test-Path $p)) { Fail "Missing $p - verify the game files in Steam and try again." }
  $ok = ((Get-Item $p).Length -eq [int64]$m.Value.size) -and ((Get-HeadMd5 $p ([int64]$m.Value.head_len)) -eq $m.Value.head_md5)
  if (-not $ok) {
    Fail ("Your $($m.Name) map is a different version than this build was made for (Valve updated it, or the game " +
          "files are modified). Wait for an updated Daylock build. If you haven't updated Deadlock recently, verify " +
          "the game files in Steam and try again.")
  }
}
Write-Host 'Map versions match.' -ForegroundColor Green

if ($Mode -eq 'ask') {
  Write-Host ''
  Write-Host 'How do you want to install it?'
  Write-Host '  1  Deadlock Mod Manager (recommended): makes a zip you add with Add Local Mod'
  Write-Host '  2  Straight into the game''s addons folder (no mod manager)'
  $c = (Read-Host 'Choose 1 or 2 [1]').Trim()
  $Mode = if ($c -eq '2') { 'addons' } else { 'dmm' }
}
$addons = Join-Path $game 'game\citadel\addons'
if ($Mode -eq 'addons') {
  $gi = Get-Content (Join-Path $game 'game\citadel\gameinfo.gi') -Raw
  if ($gi -notmatch '(?m)^\s*Game\s+citadel/addons\s*$') {
    Fail ("The game's addons folder isn't switched on (gameinfo.gi has no 'Game citadel/addons' line), so a mod " +
          "copied there would not load. Use option 1 with Deadlock Mod Manager, which switches it on for you.")
  }
  if (Get-Process deadlock -ErrorAction SilentlyContinue) { Fail 'Close Deadlock first, then run the installer again.' }
  New-Item -ItemType Directory -Force $addons | Out-Null
  $name = $null
  for ($i = 99; $i -ge 10; $i--) { if (-not (Test-Path (Join-Path $addons ('pak{0:D2}_dir.vpk' -f $i)))) { $name = 'pak{0:D2}_dir.vpk' -f $i; break } }
  if (-not $name) { Fail "No free pakNN_dir.vpk name left in $addons." }
  $outFile = Join-Path $addons $name
} else {
  $outFile = Join-Path $here '{ZIP}.zip'
  if (Test-Path $outFile) { Remove-Item $outFile -Force }
}

# copy the recipe's byte ranges (from patch.bin and your map files) into the output, checking the MD5 on the way
function Write-Mod($dst) {
  $src = @{ p = [IO.File]::OpenRead($patchPath) }
  foreach ($m in $recipe.stock.PSObject.Properties) { $src[$m.Name] = [IO.File]::OpenRead((Join-Path $maps "$($m.Name).vpk")) }
  try {
    $md5 = [Security.Cryptography.MD5]::Create()
    $buf = New-Object byte[] (8MB)
    [int64]$total = $recipe.output_size; [int64]$done = 0; $lastPct = -1
    foreach ($s in $recipe.segments) {
      $f = $src[[string]$s[0]]
      $f.Position = [int64]$s[1]
      [int64]$left = $s[2]
      while ($left -gt 0) {
        $n = $f.Read($buf, 0, [int][Math]::Min([int64]$buf.Length, $left))
        if ($n -le 0) { throw "unexpected end of $($s[0])" }
        [void]$md5.TransformBlock($buf, 0, $n, $null, 0)
        $dst.Write($buf, 0, $n)
        $left -= $n; $done += $n
      }
      $pct = [int](100 * $done / $total)
      if ($pct -ne $lastPct) { Write-Progress -Activity 'Building the mod from your game files' -PercentComplete $pct; $lastPct = $pct }
    }
    [void]$md5.TransformFinalBlock($buf, 0, 0)
    $hex = ($md5.Hash | ForEach-Object { $_.ToString('x2') }) -join ''
    if ($done -ne $total -or $hex -ne $recipe.output_md5) { throw 'The rebuilt file does not match (checksum). Verify the game files in Steam and try again.' }
  } finally {
    Write-Progress -Activity 'Building the mod from your game files' -Completed
    foreach ($f in $src.Values) { $f.Dispose() }
  }
}

$good = $false
try {
  if ($Mode -eq 'addons') {
    $fs = [IO.File]::Open($outFile, [IO.FileMode]::CreateNew)
    try { Write-Mod $fs } finally { $fs.Dispose() }
  } else {
    Add-Type -AssemblyName System.IO.Compression
    $zfs = [IO.File]::Open($outFile, [IO.FileMode]::CreateNew)
    $zip = New-Object IO.Compression.ZipArchive($zfs, [IO.Compression.ZipArchiveMode]::Create)
    try {
      $es = $zip.CreateEntry($recipe.output, [IO.Compression.CompressionLevel]::NoCompression).Open()
      try { Write-Mod $es } finally { $es.Dispose() }
      $readme = "$($recipe.name) $($recipe.version)`r`n`r`nDeadlock Mod Manager: Mods Library > Add mods > Add Local Mod, pick this zip.`r`n" +
                "Manual: copy pak99_dir.vpk into <Steam>\steamapps\common\Deadlock\game\citadel\addons\ (any free pakNN_dir.vpk name).`r`n"
      $w = New-Object IO.StreamWriter($zip.CreateEntry('README.txt').Open())
      $w.Write($readme); $w.Dispose()
    } finally { $zip.Dispose(); $zfs.Dispose() }
  }
  $good = $true
} catch {
  Fail $_.Exception.Message
} finally {
  if (-not $good -and (Test-Path $outFile)) { Remove-Item $outFile -Force }
}

Write-Host ''
if ($Mode -eq 'addons') {
  Write-Host "Installed: $outFile" -ForegroundColor Green
  Write-Host ''
  Write-Host 'Start Deadlock and it is on. To remove it later, delete that file (with Deadlock closed).'
  Write-Host 'Turn off or delete any other Daylock version first - only one can be active.'
} else {
  Write-Host "Done: $outFile" -ForegroundColor Green
  Write-Host ''
  Write-Host 'Add it to Deadlock Mod Manager (with Deadlock closed): Mods Library > Add mods > Add Local Mod,'
  Write-Host 'pick that zip, then switch it on. Turn off any other Daylock version first - only one can be active.'
}
Write-Host 'You can delete patch.bin and the installer afterwards.'
