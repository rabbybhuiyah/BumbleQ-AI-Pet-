# Starts everything Bumble Q needs: Docker and the dashboard, the camera agent, then Bumble Q.
# Double-click "Start Bumble Q" on the desktop. Whatever runs already is left alone.
# Bumble Q and the agent live in this window: closing it puts them to sleep.
$root = $PSScriptRoot
$edge = Join-Path $root 'edge'
$python = Join-Path $edge '.venv\Scripts\python.exe'
$Host.UI.RawUI.WindowTitle = 'Bumble Q - keep this window open'

function Write-Step($text) { Write-Host "  $text" -ForegroundColor Cyan }
function Write-Good($text) { Write-Host "  [ok] $text" -ForegroundColor Green }
function Exit-WithHelp($text) {
    Write-Host "`n  Oops! $text" -ForegroundColor Yellow
    Write-Host '  Close this window, fix that, and double-click Start Bumble Q again.'
    Read-Host '  Press Enter to close'
    exit 1
}
function Test-Web($url) {  # any answer at all means it is up
    (& curl.exe -s -o NUL -m 3 -w '%{http_code}' $url) -ne '000'
}
function Test-Docker { & cmd.exe /c 'docker info >NUL 2>&1'; $LASTEXITCODE -eq 0 }
function Wait-Until([scriptblock]$ready, [int]$seconds) {
    $until = (Get-Date).AddSeconds($seconds)
    while (-not (& $ready)) {
        if ((Get-Date) -gt $until) { Write-Host ''; return $false }
        Write-Host '.' -NoNewline -ForegroundColor DarkGray
        Start-Sleep 2
    }
    Write-Host "`r" -NoNewline
    return $true
}
function Test-Part($module) {
    [bool](Get-CimInstance Win32_Process -Filter "Name='python.exe'" | Where-Object { $_.CommandLine -match "-m\s+$module(\s|$)" })
}
function Start-Part($module, $options, $logName) {
    $log = Join-Path $edge $logName
    $line = '/d /c ""{0}" -m {1} {2} >> "{3}" 2>&1"' -f $python, $module, $options, $log
    Start-Process cmd.exe -ArgumentList $line -WorkingDirectory $edge -NoNewWindow
}

function Test-PiLink {
    [bool](Get-CimInstance Win32_Process -Filter "Name='cmd.exe'" | Where-Object { $_.CommandLine -match 'link-pi\.cmd' })
}
function Start-PiLink {  # connects the Raspberry Pi whenever it is on, see link-pi.cmd
    Start-Process cmd.exe -ArgumentList ('/d /c ""{0}""' -f (Join-Path $root 'link-pi.cmd')) -WorkingDirectory $root -NoNewWindow
}

Write-Host "`n  Waking up Bumble Q...`n" -ForegroundColor Magenta
if (-not (Test-Path $python)) { Exit-WithHelp "Its Python is missing: $python" }
$settings = Join-Path $edge '.env'
if (-not (Test-Path $settings)) { Exit-WithHelp 'Its keys are missing (edge\.env).' }
foreach ($line in Get-Content $settings) {  # the agent reads it from here, so it shows in no command line
    if ($line -match '^\s*RV_DEVICE_TOKEN\s*=\s*(.+?)\s*$') { $env:RV_DEVICE_TOKEN = $Matches[1] }
    if ($line -match '^\s*BUMBLE_PI\s*=\s*(.+?)\s*$') { $env:BUMBLE_PI = $Matches[1] }
}
$env:PYTHONIOENCODING = 'utf-8'
$env:PYTHONUNBUFFERED = '1'

if (-not (Test-Docker)) {
    Write-Step 'Starting Docker (this can take a few minutes)'
    $docker = Join-Path $env:ProgramFiles 'Docker\Docker\Docker Desktop.exe'
    if (-not (Test-Path $docker)) { Exit-WithHelp 'Docker Desktop is not installed.' }
    Start-Process $docker
    if (-not (Wait-Until { Test-Docker } 300)) { Exit-WithHelp 'Docker did not start in 5 minutes.' }
}
Write-Good 'Docker'

if (-not ((Test-Web 'http://localhost:8010/') -and (Test-Web 'http://localhost:3000/'))) {
    Write-Step 'Starting the dashboard'
    Push-Location $root
    & cmd.exe /c 'docker compose up -d --no-recreate 2>&1'
    $failed = $LASTEXITCODE -ne 0
    Pop-Location
    if ($failed) { Exit-WithHelp 'The dashboard did not start. The lines above say why.' }
    if (-not (Wait-Until { (Test-Web 'http://localhost:8010/') -and (Test-Web 'http://localhost:3000/') } 120)) {
        Exit-WithHelp 'The dashboard started but does not answer.'
    }
}
Write-Good 'Dashboard'

$parts = @(
    @{ Module = 'agent.main'; Options = '--api http://localhost:8010 --live-port 8090'; Log = 'agent.log'; Name = 'Camera agent'
       Ready = { Test-Web 'http://127.0.0.1:8090/' } },
    @{ Module = 'pet.main'; Options = '--api http://localhost:8010'; Log = 'pet.log'; Name = 'Bumble Q'
       Ready = { Test-Web 'http://127.0.0.1:8091/state.json' } }
)
$mine = @()
foreach ($part in $parts) {
    if (Test-Part $part.Module) { Write-Good "$($part.Name) (was already running)"; continue }
    Write-Step "Starting $($part.Name)"
    Start-Part $part.Module $part.Options $part.Log
    $mine += $part
    if (-not (Wait-Until $part.Ready 120)) { Exit-WithHelp "$($part.Name) did not start. See edge\$($part.Log)." }
    Write-Good $part.Name
}

$piLink = $env:BUMBLE_PI -and ($env:BUMBLE_PI -ne 'off') -and [bool](Get-Command ssh.exe -ErrorAction SilentlyContinue)
if ($piLink -and -not (Test-PiLink)) { Start-PiLink; $mine += 'pi link' }
if ($piLink) { Write-Good 'Raspberry Pi link (it connects whenever the Pi is on)' }

Start-Process 'http://localhost:3000'
if (-not $mine) {
    Write-Host "`n  Everything was already running. This window can close." -ForegroundColor Magenta
    Start-Sleep 6
    exit 0
}
Write-Host "`n  Bumble Q is awake! Say `"Bumble Q`" to talk." -ForegroundColor Magenta
Write-Host '  Keep this window open. Closing it puts Bumble Q to sleep.'
$restarts = 0
while ($true) {  # wakes a part again if it stops by itself
    Start-Sleep 10
    if ($piLink -and -not (Test-PiLink)) { Start-PiLink }
    foreach ($part in $parts) {
        if (Test-Part $part.Module) { continue }
        $restarts++
        if ($restarts -gt 10) { Exit-WithHelp "$($part.Name) keeps stopping. See edge\$($part.Log)." }
        Write-Step "$(Get-Date -Format HH:mm) $($part.Name) stopped, starting it again"
        Start-Part $part.Module $part.Options $part.Log
        Start-Sleep 20
    }
}
