# AppWindow.ps1 -- run a local web app like a desktop program: no console, its own window.
#
# Started by the app's .vbs (WScript runs it with no window at all), so nothing flashes up:
#   1. If the app already answers on its port, only a window is opened, and closing it stops
#      nothing -- this launcher did not start that server.
#   2. Otherwise the server is started HIDDEN, its output going to a log file, and the launcher
#      waits for it to answer. If it does not, a message box shows the end of the log: a hidden
#      console that dies takes its reason with it.
#   3. The page opens in an APP WINDOW (Chrome, else Edge: --app with a profile of its own, so
#      it is a window of its own, not a tab among the operator's). When that window is closed
#      the server is asked to exit (POST /api/app/exit) -- the same request for a plain Python
#      server, one running elevated (the SD-Card Creator) and one inside WSL (RoboStudio).
#   4. With neither browser installed (Windows 10 LTSC 2019 ships only the old Edge) the page
#      opens in the default browser, which cannot be watched, and the server keeps running
#      until its Stop shortcut is used.
#
# Kept identical in every installer (tools/app-window/ is the original; each installer copies it).
param(
    [Parameter(Mandatory = $true)][string]$Name,          # window and log name, e.g. "RoboStudio RT"
    [Parameter(Mandatory = $true)][int]$Port,
    [string]$Path = "/",                                   # page to open
    [string]$ReadyPath = "/",                              # answers 200 once the server is up
    [string]$ServerBat,                                    # the app's launcher, run as  <bat> /serve
                                                           # (absent: open a window only)
    [string]$WorkDir,
    [switch]$Elevate,                                      # start the server as Administrator
    [int]$StartTimeoutS = 60,
    [int]$Width = 1500,
    [int]$Height = 950,
    [switch]$Fullscreen                                    # open filling the screen (F11 leaves it):
                                                           # an operator panel, not a desktop window
)
$ErrorActionPreference = "Stop"
Add-Type -AssemblyName System.Windows.Forms

$base = "http://127.0.0.1:$Port"
$state = Join-Path $env:LOCALAPPDATA ("Robotek\" + ($Name -replace '[^A-Za-z0-9_-]', '-'))
New-Item -ItemType Directory -Force -Path $state | Out-Null
$log = Join-Path $state "server.log"

function Answers([string]$p) {
    try {
        $r = Invoke-WebRequest -UseBasicParsing -TimeoutSec 2 -Uri ($base + $p)
        return ($r.StatusCode -ge 200 -and $r.StatusCode -lt 500)
    } catch {
        if ($_.Exception.Response) { return $true }          # an HTTP error is still a server
        return $false
    }
}

function Fail([string]$why) {
    $tail = ""
    if (Test-Path $log) { $tail = (Get-Content $log -Tail 25 -ErrorAction SilentlyContinue) -join "`r`n" }
    [System.Windows.Forms.MessageBox]::Show("$Name could not start.`r`n`r`n$why`r`n`r`nLog: $log`r`n`r`n$tail",
        $Name, "OK", "Error") | Out-Null
    exit 1
}

# --- 1/2. the server -----------------------------------------------------------------------
# ONE START AT A TIME. Two clicks while the first server is still coming up (WSL takes a while
# after a restart) both found nothing answering and both started a server: two copies, each
# polling the machine. The start is held under a per-app mutex; a second launch waits for it,
# then finds the server answering and only opens a window. Released once the server answers; a
# launcher that dies holding it leaves it abandoned, which the next one takes over.
$startLock = New-Object System.Threading.Mutex($false, ("Local\Robotek-" + ($Name -replace '[^A-Za-z0-9_-]', '-') + "-start"))
$haveLock = $false
try { $haveLock = $startLock.WaitOne(($StartTimeoutS + 15) * 1000) }
catch [System.Threading.AbandonedMutexException] { $haveLock = $true }
$startedHere = $false
if (-not (Answers $ReadyPath)) {
    if (-not $ServerBat) { Fail "It is not running, and this shortcut does not start it." }
    # A LEFTOVER OF THE LAST RUN. When the server ends, its hidden cmd can be left at "Terminate
    # batch job (Y/N)?", waiting for an answer nobody can give -- and it still has the log open,
    # so writing the log below failed and this (hidden) launcher died without a word: the
    # shortcut then did nothing at all. The server does not answer, so whatever still runs
    # "<bat> /serve" -- and what it started -- is a leftover: it goes.
    $batLike = "*" + $ServerBat + "*/serve*"
    $left = @(Get-CimInstance Win32_Process -ErrorAction SilentlyContinue | Where-Object { $_.CommandLine -like $batLike })
    foreach ($p in $left) {
        Get-CimInstance Win32_Process -Filter "ParentProcessId=$($p.ProcessId)" -ErrorAction SilentlyContinue |
            ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
        Stop-Process -Id $p.ProcessId -Force -ErrorAction SilentlyContinue
    }
    if ($left.Count) { Start-Sleep -Milliseconds 500 }
    try { "=== $(Get-Date -Format s) starting $ServerBat /serve" | Out-File -FilePath $log -Encoding utf8 }
    catch { Fail "Its log cannot be written (another program has it open): $($_.Exception.Message)" }
    # The app's own launcher finds its Python, its WSL distribution and its files; /serve makes
    # it run the server in the foreground and nothing else. cmd does the redirection, which an
    # elevated process cannot have done for it by a normal one. Its input is NUL, so a
    # "Terminate batch job (Y/N)?" ends at once instead of waiting for a keyboard it has not got.
    $cmdline = '/d /c ""' + $ServerBat + '" /serve < NUL >> "' + $log + '" 2>&1"'
    $sp = @{ FilePath = "cmd.exe"; ArgumentList = $cmdline; WindowStyle = "Hidden" }
    if ($WorkDir) { $sp.WorkingDirectory = $WorkDir } else { $sp.WorkingDirectory = (Split-Path -Parent $ServerBat) }
    if ($Elevate) { $sp.Verb = "RunAs" }
    try { Start-Process @sp | Out-Null }
    catch { Fail "Administrator rights were declined; they are needed to open a card for writing." }
    $startedHere = $true
    $t0 = Get-Date
    while (-not (Answers $ReadyPath)) {
        if (((Get-Date) - $t0).TotalSeconds -gt $StartTimeoutS) {
            Fail "It did not answer on port $Port within $StartTimeoutS s."
        }
        Start-Sleep -Milliseconds 400
    }
}
if ($haveLock) { try { $startLock.ReleaseMutex() } catch {} }

# --- 3. the window -------------------------------------------------------------------------
function FindBrowser {
    foreach ($exe in @("chrome.exe", "msedge.exe")) {
        foreach ($hive in @("HKCU:", "HKLM:")) {
            $k = "$hive\SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\$exe"
            try { $p = (Get-ItemProperty -Path $k -ErrorAction Stop).'(default)'; if ($p -and (Test-Path $p)) { return $p } } catch {}
        }
    }
    foreach ($p in @("$env:ProgramFiles\Google\Chrome\Application\chrome.exe",
                     "${env:ProgramFiles(x86)}\Google\Chrome\Application\chrome.exe",
                     "$env:LOCALAPPDATA\Google\Chrome\Application\chrome.exe",
                     "${env:ProgramFiles(x86)}\Microsoft\Edge\Application\msedge.exe",
                     "$env:ProgramFiles\Microsoft\Edge\Application\msedge.exe")) {
        if ($p -and (Test-Path $p)) { return $p }
    }
    return $null
}

$url = "http://localhost:$Port$Path"
$browser = FindBrowser
if (-not $browser) {
    Start-Process $url
    exit 0
}
$profileDir = Join-Path $state "window"

# ONE WINDOW PER APP. Started again (its shortcut, another app's button) while its window is open,
# the app's window comes to the front and no second one opens: two windows of one HMI would be two
# operator stations on one PC. Held under a per-app lock until the new window shows, so two quick
# clicks do not open one each.
Add-Type -Namespace RW -Name W -MemberDefinition '[DllImport("user32.dll")] public static extern bool SetForegroundWindow(IntPtr h); [DllImport("user32.dll")] public static extern bool ShowWindow(IntPtr h, int n); [DllImport("user32.dll")] public static extern bool IsIconic(IntPtr h); [DllImport("user32.dll")] public static extern void keybd_event(byte k, byte s, uint f, UIntPtr e); public delegate bool CB(IntPtr h, IntPtr l); [DllImport("user32.dll")] public static extern bool EnumWindows(CB c, IntPtr l); [DllImport("user32.dll")] public static extern bool IsWindowVisible(IntPtr h); [DllImport("user32.dll")] public static extern uint GetWindowThreadProcessId(IntPtr h, out uint p); [DllImport("user32.dll", CharSet=CharSet.Unicode)] public static extern int GetClassName(IntPtr h, System.Text.StringBuilder s, int n); [DllImport("user32.dll")] public static extern int GetWindowTextLength(IntPtr h); public static IntPtr Of(int[] pids) { IntPtr f = IntPtr.Zero; EnumWindows(delegate(IntPtr h, IntPtr l) { if (!IsWindowVisible(h) || GetWindowTextLength(h) == 0) return true; uint p; GetWindowThreadProcessId(h, out p); if (System.Array.IndexOf(pids, (int)p) < 0) return true; var c = new System.Text.StringBuilder(64); GetClassName(h, c, 64); if (!c.ToString().StartsWith("Chrome_WidgetWin")) return true; f = h; return false; }, IntPtr.Zero); return f; }'
function ProfileWindow {
    $pids = [int[]]@(Get-CimInstance Win32_Process -Filter "Name='chrome.exe' OR Name='msedge.exe'" -ErrorAction SilentlyContinue |
                     Where-Object { $_.CommandLine -like "*--user-data-dir=$profileDir*" } | ForEach-Object { [int]$_.ProcessId })
    if ($pids.Count -eq 0) { return [IntPtr]::Zero }
    return [RW.W]::Of($pids)
}
$winLock = New-Object System.Threading.Mutex($false, ("Local\Robotek-" + ($Name -replace '[^A-Za-z0-9_-]', '-') + "-window"))
$haveWin = $false
try { $haveWin = $winLock.WaitOne(30000) }
catch [System.Threading.AbandonedMutexException] { $haveWin = $true }
$open = ProfileWindow
if ($open -ne [IntPtr]::Zero) {
    if ([RW.W]::IsIconic($open)) { [void][RW.W]::ShowWindow($open, 9) }
    [RW.W]::keybd_event(0x12, 0, 0, [UIntPtr]::Zero)          # Alt: lets a background process
    [void][RW.W]::SetForegroundWindow($open)                    # bring a window to the front
    [RW.W]::keybd_event(0x12, 0, 2, [UIntPtr]::Zero)
    if ($haveWin) { try { $winLock.ReleaseMutex() } catch {} }
    exit 0
}

# NO PASSWORD IS KEPT IN THE WINDOW. Its browser profile is the app's own, and Chrome / Edge offered
# to save a password typed into it (the board's, the developer page's) and filled it in next time.
# None of the apps wants that: the board login has its own encrypted store, the rest are asked
# each time. So, before the window opens and while no window of this profile runs: the browser's
# password manager is switched off in the profile (credentials_enable_service and
# profile.password_manager_enabled, the keys Chrome and Edge both read), and any password it kept
# before is deleted ("Login Data"). The pages' fields are not password fields either (pw-mask).
function NoSavedPasswords([string]$dir) {
    try {
        $open = @(Get-CimInstance Win32_Process -Filter "Name='chrome.exe' OR Name='msedge.exe'" -ErrorAction SilentlyContinue |
                  Where-Object { $_.CommandLine -like "*--user-data-dir=$dir*" }).Count
        if ($open -gt 0) { return }
        $def = Join-Path $dir "Default"
        New-Item -ItemType Directory -Force -Path $def | Out-Null
        foreach ($f in @("Login Data", "Login Data-journal", "Login Data For Account", "Login Data For Account-journal")) {
            $p = Join-Path $def $f
            if (Test-Path -LiteralPath $p) { Remove-Item -LiteralPath $p -Force -ErrorAction SilentlyContinue }
        }
        $pref = Join-Path $def "Preferences"
        $j = $null
        if (Test-Path -LiteralPath $pref) {
            try { $j = [IO.File]::ReadAllText($pref) | ConvertFrom-Json } catch { $j = $null }
        }
        if ($null -eq $j) { $j = New-Object psobject }
        if ($j.credentials_enable_service -eq $false -and $j.profile -and $j.profile.password_manager_enabled -eq $false) { return }
        $j | Add-Member -NotePropertyName credentials_enable_service -NotePropertyValue $false -Force
        if (-not $j.profile) { $j | Add-Member -NotePropertyName profile -NotePropertyValue (New-Object psobject) -Force }
        $j.profile | Add-Member -NotePropertyName password_manager_enabled -NotePropertyValue $false -Force
        # no BOM: the browser reads a BOM as a broken file and starts the profile afresh
        [IO.File]::WriteAllText($pref, ($j | ConvertTo-Json -Depth 100 -Compress), (New-Object Text.UTF8Encoding $false))
    } catch {}
}
NoSavedPasswords $profileDir

$bargs = @("--app=$url", "--user-data-dir=$profileDir", "--no-first-run", "--no-default-browser-check",
           "--window-size=$Width,$Height")
if ($Fullscreen) { $bargs += "--start-fullscreen" }
Start-Process -FilePath $browser -ArgumentList $bargs | Out-Null

# The window is open while any browser process of THIS profile lives. The first process can
# hand over to another and exit, so the profile, not a process id, is what is watched.
$needle = "*--user-data-dir=$profileDir*"
function WindowOpen {
    $n = @(Get-CimInstance Win32_Process -Filter "Name='chrome.exe' OR Name='msedge.exe'" -ErrorAction SilentlyContinue |
           Where-Object { $_.CommandLine -like $needle }).Count
    return ($n -gt 0)
}
$t0 = Get-Date
while (-not (WindowOpen) -and ((Get-Date) - $t0).TotalSeconds -lt 20) { Start-Sleep -Milliseconds 300 }
while ((ProfileWindow) -eq [IntPtr]::Zero -and ((Get-Date) - $t0).TotalSeconds -lt 20) { Start-Sleep -Milliseconds 300 }
if ($haveWin) { try { $winLock.ReleaseMutex() } catch {} }
while (WindowOpen) { Start-Sleep -Seconds 1 }

# --- 4. closed: stop what this launcher started --------------------------------------------
if ($startedHere) {
    try { Invoke-WebRequest -UseBasicParsing -Method Post -TimeoutSec 5 -Uri "$base/api/app/exit" -Body "{}" -ContentType "application/json" -Headers @{ "X-App-Window" = "exit" } | Out-Null } catch {}
}
exit 0
