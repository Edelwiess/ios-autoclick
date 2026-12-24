# 启动 iPhone 上的 WebDriverAgent，并把手机 8100 端口转发到本机 localhost:8100
# 用法：在 PowerShell 里运行  .\start-wda.ps1   （保持窗口不关；Ctrl+C 结束）
$ErrorActionPreference = 'Stop'
$ios = Join-Path $PSScriptRoot 'go-ios\ios.exe'
$env:ENABLE_GO_IOS_AGENT = 'user'   # iOS 17+ 用用户态隧道，无需管理员

# 1. 找到手机上装好的 WDA 的 bundle id（Sideloadly 签名后可能带后缀）
$apps = & $ios apps --list 2>$null
$bid = ($apps | Select-String -Pattern '^\S*WebDriverAgentRunner\S*' | Select-Object -First 1).Matches.Value
if (-not $bid) { $bid = ($apps | Select-String -Pattern '(\S*xctrunner\S*)' | Select-Object -First 1).Matches.Groups[1].Value }
if (-not $bid) { throw "手机上没找到 WebDriverAgent，请先用 Sideloadly 安装 WebDriverAgent.ipa" }
Write-Host "WDA bundle id: $bid"

# 2. 挂载开发者磁盘镜像（go-ios 不认 Apple TSS 证书，改用 pymobiledevice3）
$env:PYTHONWARNINGS = 'ignore'
python -m pymobiledevice3 mounter auto-mount

# 3. 后台启动 WDA
$log = Join-Path $PSScriptRoot 'wda.log'
$p = Start-Process -FilePath $ios -ArgumentList @('runwda', "--bundleid=$bid", "--testrunnerbundleid=$bid", '--xctestconfig=WebDriverAgentRunner.xctest') `
     -RedirectStandardOutput $log -RedirectStandardError "$log.err" -PassThru -WindowStyle Hidden
Write-Host "runwda 已启动 (pid $($p.Id))，日志: $log"

# 4. 端口转发：9100 = 视频流（recorder.py 用），后台；8100 = 控制，前台（Ctrl+C 结束时一并停止）
$m = Start-Process -FilePath $ios -ArgumentList @('forward', '9100', '9100') -PassThru -WindowStyle Hidden
try {
    & $ios forward 8100 8100
} finally {
    Stop-Process -Id $p.Id, $m.Id -ErrorAction SilentlyContinue
}

