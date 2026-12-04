# Installs or updates the Nova Kine status light for the current Windows user.
#   .\install.ps1                 install or update, then start it
#   .\install.ps1 -ClaudeHooks    also add the Claude Code hooks
#   .\install.ps1 -Uninstall      stop it and remove the hooks and login shortcut
param([switch]$ClaudeHooks, [switch]$Uninstall)
$ErrorActionPreference = 'Stop'

$dest = Join-Path $HOME '.nova-kine-light'
$python = Join-Path $dest 'venv\Scripts\python.exe'
$link = Join-Path ([Environment]::GetFolderPath('Startup')) 'Nova Kine light.lnk'

function Run { & $args[0] $args[1..($args.Count - 1)]; if ($LASTEXITCODE) { throw "Failed: $args" } }

Get-CimInstance Win32_Process -Filter "Name = 'pythonw.exe'" | Where-Object { $_.CommandLine -like '*nova_kine_light.py*' } |
    ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }

if ($Uninstall) {
    if (Test-Path $python) { Run $python "$dest\app\claude_code_hook.py" uninstall }
    Remove-Item $link -ErrorAction SilentlyContinue
    "Uninstalled. Your config is still in $dest; delete that folder to remove everything."
    "Unplug the keyboard and plug it back in to restore its own lighting."
    return
}

foreach ($d in 'app', 'sources', 'state', 'triggers') { New-Item -ItemType Directory -Force (Join-Path $dest $d) | Out-Null }
if (-not (Test-Path $python)) {
    if (Get-Command py -ErrorAction SilentlyContinue) { Run py -3 -m venv "$dest\venv" } else { Run python -m venv "$dest\venv" }
}
Run $python -m pip install --quiet --disable-pip-version-check -r "$PSScriptRoot\requirements.txt"

Remove-Item "$dest\app\*" -Recurse -Force
Copy-Item "$PSScriptRoot\nova_kine_light.py", "$PSScriptRoot\layers.py", "$PSScriptRoot\via.py", "$PSScriptRoot\color_test.py", "$PSScriptRoot\claude_code_hook.py", "$PSScriptRoot\sources" "$dest\app" -Recurse
if (-not (Test-Path "$dest\config.json")) { Copy-Item "$PSScriptRoot\config.example.json" "$dest\config.json" }
if ($ClaudeHooks) { Run $python "$dest\app\claude_code_hook.py" install }

$s = (New-Object -ComObject WScript.Shell).CreateShortcut($link)
$s.TargetPath = Join-Path $dest 'venv\Scripts\pythonw.exe'
$s.Arguments = '"' + (Join-Path $dest 'app\nova_kine_light.py') + '"'
$s.WorkingDirectory = $dest
$s.Save()
# Started by Explorer, not this script: a Claude desktop update closes everything started from a Claude session
explorer.exe $link
"Installed to $dest and started. Right-click the tray icon and choose Edit config to set it up."
