# 도깨비 목소리 설치 — 관리자 권한 없이 현재 사용자에게 설치합니다.
$ErrorActionPreference = 'Stop'
$src = Join-Path $PSScriptRoot 'DokkaebiVoice'
$dst = Join-Path $env:LOCALAPPDATA 'Programs\DokkaebiVoice'
if (-not (Test-Path (Join-Path $src 'DokkaebiVoice.exe'))) { Write-Host '압축을 먼저 푼 뒤 설치.bat 을 실행해 주세요.'; exit 1 }
if (Get-Process DokkaebiVoice -ErrorAction SilentlyContinue) {
    Write-Host '실행 중인 도깨비 목소리를 끄고 설치합니다…'
    Get-Process DokkaebiVoice | Stop-Process -Force
    Start-Sleep -Seconds 1
}
Write-Host '설치 중…' $dst
if (Test-Path $dst) { Remove-Item $dst -Recurse -Force }
New-Item -ItemType Directory -Force $dst | Out-Null
Copy-Item (Join-Path $src '*') $dst -Recurse -Force
foreach ($f in @('사용법.md', 'LICENSE', 'THIRD_PARTY_NOTICES.md', '제거.bat', 'uninstall.ps1')) {
    Copy-Item (Join-Path $PSScriptRoot $f) $dst -Force -ErrorAction SilentlyContinue
}
Get-ChildItem $dst -Recurse -File | Unblock-File   # 인터넷에서 받은 파일 표시 제거 (실행 경고 줄이기)
$exe = Join-Path $dst 'DokkaebiVoice.exe'
$ws = New-Object -ComObject WScript.Shell
foreach ($dir in @([Environment]::GetFolderPath('Desktop'), [Environment]::GetFolderPath('Programs'))) {
    $lnk = $ws.CreateShortcut((Join-Path $dir '도깨비 목소리.lnk'))
    $lnk.TargetPath = $exe
    $lnk.WorkingDirectory = $dst
    $lnk.IconLocation = $exe + ',0'
    $lnk.Description = '폰에서 보낸 말을 PC에서 무서운 목소리로'
    $lnk.Save()
}
# 자동 실행을 켜 둔 경우 새 경로로 갱신
$run = 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Run'
if (Get-ItemProperty $run -Name DokkaebiVoice -ErrorAction SilentlyContinue) {
    Set-ItemProperty $run -Name DokkaebiVoice -Value ('"' + $exe + '" --tray')
}
Write-Host ''
Write-Host '설치 완료. 바탕화면의 [도깨비 목소리] 를 실행하세요.'
Write-Host '처음 실행할 때 Windows 방화벽 창이 뜨면 [개인 네트워크] 를 허용해 주세요.'
Start-Process $exe
