# 도깨비 목소리 제거 (설정·자주 쓰는 말은 남겨 둠)
$dst = Join-Path $env:LOCALAPPDATA 'Programs\DokkaebiVoice'
Get-Process DokkaebiVoice -ErrorAction SilentlyContinue | Stop-Process -Force
Start-Sleep -Seconds 1
foreach ($dir in @([Environment]::GetFolderPath('Desktop'), [Environment]::GetFolderPath('Programs'))) {
    Remove-Item (Join-Path $dir '도깨비 목소리.lnk') -ErrorAction SilentlyContinue
}
Remove-ItemProperty 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Run' -Name DokkaebiVoice -ErrorAction SilentlyContinue
Set-Location $env:TEMP
Remove-Item $dst -Recurse -Force -ErrorAction SilentlyContinue
Write-Host '제거했습니다. 설정과 자주 쓰는 말(%APPDATA%\DokkaebiVoice)은 남아 있습니다.'
