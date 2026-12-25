# Installs Nicole or Noelle for the person who is signed in. Running it again repairs or updates her, and keeps your names and logins.
param([ValidateSet('Nicole', 'Noelle')]$Who = 'Noelle', $App = "$env:USERPROFILE\$Who",
    $Data = "$env:USERPROFILE\$(if ($Who -eq 'Nicole') { '.hey-claude' } else { '.noelle' })", [switch]$FilesOnly)  # FilesOnly is for testing
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'  # downloads are much faster without the bar
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
$here = $PSScriptRoot
$from = "$here\$($Who.ToLower())"
$model = 'qwen3.5:4b'

function Step($text) { Write-Host "`n== $text" -ForegroundColor Green }
function Stop-Here($text) { Write-Host "`n$text" -ForegroundColor Yellow; exit 1 }
function Install-App($id, $name, $site) {
    if (-not (Get-Command winget -ErrorAction SilentlyContinue)) { Stop-Here "Please install $name from $site, then run this again." }
    Write-Host "Installing $name. If it asks about terms, read them and answer Y to go on."
    winget install --id $id -e --source winget | Out-Host
}
function Find-Python {
    $places = "$env:LOCALAPPDATA\Programs\Python\Python313\python.exe", "$env:ProgramFiles\Python313\python.exe"
    $places += @(Get-Command python -All -ErrorAction SilentlyContinue | Where-Object { $_.Source -notlike '*\WindowsApps\*' } | ForEach-Object { $_.Source })
    foreach ($place in $places) {
        if ($place -and (Test-Path $place)) {
            $version = & $place -c "import sys, struct; print('%d.%d %d' % (*sys.version_info[:2], struct.calcsize('P') * 8))"
            if ($version -eq '3.13 64') { return $place }
        }
    }
}

if ((Get-PSDrive ($env:USERPROFILE.Substring(0, 1))).Free -lt 9GB) { Stop-Here "$Who needs about 9 GB of free space on this drive." }
if (-not $FilesOnly -and (Get-CimInstance Win32_Process | Where-Object { $_.Name -like 'python*.exe' -and $_.CommandLine -like "*$App\hey_claude.py*" })) {
    Stop-Here "$Who is running. Click her icon by the clock, choose Quit, and run this again."
}

Step "1 of 6: Copying $Who"
New-Item -ItemType Directory -Force $App, $Data, "$Data\kokoro" | Out-Null
$names = 'Artist names.txt', 'Song names.txt', 'Pronunciations.txt'
Get-ChildItem $from | Where-Object { $names -notcontains $_.Name } | Copy-Item -Destination $App -Recurse -Force
foreach ($file in $names) { if (-not (Test-Path "$App\$file")) { Copy-Item "$from\$file" $App } }
if (-not $FilesOnly -and -not (Test-Path "$Data\user name.txt")) {
    $yourName = Read-Host "What should $Who call you? (Enter to skip)"
    [IO.File]::WriteAllText("$Data\user name.txt", $yourName.Trim())  # UTF-8
}

Step '2 of 6: Python'
if (-not $FilesOnly -and -not (Test-Path "$env:SystemRoot\System32\msvcp140.dll")) { Install-App 'Microsoft.VCRedist.2015+.x64' 'the Microsoft Visual C++ files' 'https://aka.ms/vs/17/release/vc_redist.x64.exe' }
$python = Find-Python
if (-not $python) { Install-App 'Python.Python.3.13' 'Python 3.13' 'https://www.python.org/downloads/'; $python = Find-Python }
if (-not $python) { Stop-Here 'Python 3.13 was not found. Install it from https://www.python.org/downloads/ and run this again.' }
$mine = "$Data\venv\Scripts\python.exe"
if (-not (Test-Path $mine)) { & $python -m venv "$Data\venv"; if ($LASTEXITCODE) { Stop-Here 'Python could not be set up.' } }
Write-Host 'Getting her parts. This can take several minutes...'
& $mine -m pip install -q --disable-pip-version-check -r "$App\requirements.txt" -c "$here\versions.txt"
if ($LASTEXITCODE) { Stop-Here 'Some parts could not be downloaded. Check the internet connection and run this again.' }
Copy-Item "$App\requirements.txt" "$Data\installed.txt" -Force

Step '3 of 6: Her voice (350 MB)'
$voice = @{ 'kokoro-v1.0.onnx' = '7d5df8ecf7d4b1878015a32686053fd0eebe2bc377234608764cc0ef3636a6c5'; 'voices-v1.0.bin' = 'bca610b8308e8d99f32e6fe4197e7ec01679264efed0cac9140fe9c29f1fbf7d' }
foreach ($file in $voice.Keys) {
    $to = "$Data\kokoro\$file"
    if ((Test-Path $to) -and (Get-FileHash $to).Hash -eq $voice[$file]) { continue }
    Invoke-WebRequest -UseBasicParsing "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0/$file" -OutFile "$to.part"
    if ((Get-FileHash "$to.part").Hash -ne $voice[$file]) { Remove-Item "$to.part"; Stop-Here 'Her voice did not download properly. Run this again.' }
    Move-Item "$to.part" $to -Force
}

Step '4 of 6: Her ears (up to 600 MB)'
$env:HEY_CLAUDE_HOME = $Data
Push-Location $App
& $mine -B -c "from pathlib import Path; import sys, ears; ears.Ears(Path(sys.argv[1]))" $Data
$failed = $LASTEXITCODE
Pop-Location
if ($failed) { Stop-Here 'Her speech recognition could not be set up. Run this again.' }
if ($FilesOnly) { Write-Host 'Files are ready.'; exit 0 }

Step '5 of 6: Ollama, for questions (about 4.5 GB)'
$ollama = "$env:LOCALAPPDATA\Programs\Ollama\ollama.exe"
if (-not (Test-Path $ollama)) { Install-App 'Ollama.Ollama' 'Ollama' 'https://ollama.com/download' }
if (Test-Path $ollama) {
    for ($i = 0; $i -lt 30; $i++) {
        try { Invoke-WebRequest -UseBasicParsing http://127.0.0.1:11434/api/version -TimeoutSec 2 | Out-Null; break } catch {
            if ($i -eq 0) { Start-Process $ollama serve -WindowStyle Hidden }
            Start-Sleep 1
        }
    }
    & $ollama pull $model
    if ($LASTEXITCODE) { Write-Host 'That did not finish. Songs will work, but questions will not until you run this again.' -ForegroundColor Yellow }
} else { Write-Host 'Ollama is not installed. Songs will work, but questions will not.' -ForegroundColor Yellow }

Step '6 of 6: Spotify'
if (-not (Test-Path "$env:APPDATA\Spotify\Spotify.exe") -and -not (Get-AppxPackage *Spotify* -ErrorAction SilentlyContinue)) {
    Install-App 'Spotify.Spotify' 'Spotify' 'https://www.spotify.com/download'
}
if (-not (Test-Path "$Data\spotify.json")) {
    $env:HEY_CLAUDE_HOME = $Data
    & $mine -B "$App\hey_claude.py" --setup
    if ($LASTEXITCODE -or -not (Test-Path "$Data\spotify.json")) { Stop-Here 'Spotify is not connected yet. Run this again to try once more.' }
}

$shell = New-Object -ComObject WScript.Shell
foreach ($place in 'Startup', 'Programs') {  # starts with Windows, and is in the Start menu
    $link = $shell.CreateShortcut((Join-Path ([Environment]::GetFolderPath($place)) "$Who.lnk"))
    $link.TargetPath = "$Data\venv\Scripts\pythonw.exe"
    $link.Arguments = "`"$App\hey_claude.py`""
    $link.WorkingDirectory = $App
    $link.Save()
}
Start-Process "$Data\venv\Scripts\pythonw.exe" "`"$App\hey_claude.py`"" -WorkingDirectory $App
Write-Host "`nDone! Look for her icon by the clock in a moment, then say: $Who, play my liked songs." -ForegroundColor Green
Write-Host 'Sign in to the Spotify app on this PC too, if you have not yet.'
