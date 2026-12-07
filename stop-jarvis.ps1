# Stops the JARVIS desktop app, its backend (port 8000) and the web UI (port 5173).
$stopped = 0
Get-CimInstance Win32_Process -Filter "Name='pythonw.exe' OR Name='python.exe'" -ErrorAction SilentlyContinue |
    Where-Object { $_.CommandLine -like '*jarvis_desktop*' } |
    ForEach-Object {
        Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue
        Write-Host "Stopped JARVIS desktop app (PID $($_.ProcessId))" -ForegroundColor Green
        $stopped++
    }
foreach ($port in 8000, 5173) {
    $conns = Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue
    foreach ($pid_ in ($conns | Select-Object -ExpandProperty OwningProcess -Unique)) {
        try {
            $proc = Get-Process -Id $pid_ -ErrorAction Stop
            Stop-Process -Id $pid_ -Force
            Write-Host "Stopped $($proc.ProcessName) (PID $pid_) on port $port" -ForegroundColor Green
            $stopped++
        } catch { }
    }
}
if ($stopped -eq 0) { Write-Host 'JARVIS is not running.' -ForegroundColor Gray }
