# 一次性安装：Python 依赖 + go-ios + 打包好的 WebDriverAgent.ipa
# 用法：在本目录运行  .\setup.ps1
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
Set-Location $PSScriptRoot

Write-Host "1/3 安装 Python 依赖…"
python -m pip install -r requirements.txt

Write-Host "2/3 下载 go-ios…"
$gi = Invoke-RestMethod https://api.github.com/repos/danielpaulus/go-ios/releases/latest
$url = ($gi.assets | Where-Object name -eq 'go-ios-win.zip').browser_download_url
New-Item -ItemType Directory -Force dl | Out-Null
Invoke-WebRequest $url -OutFile dl\goios.zip
Expand-Archive -Force dl\goios.zip go-ios

Write-Host "3/3 下载 Appium 预编译 WebDriverAgent 并打包成 ipa…"
$wda = Invoke-RestMethod https://api.github.com/repos/appium/WebDriverAgent/releases/latest
$url = ($wda.assets | Where-Object name -eq 'WebDriverAgentRunner-Runner.zip').browser_download_url
Invoke-WebRequest $url -OutFile dl\wda.zip
if (Test-Path dl\wda) { Remove-Item -Recurse -Force dl\wda }
Expand-Archive -Force dl\wda.zip dl\wda
python -c @"
import zipfile, os, shutil
src = 'dl/wda'
shutil.rmtree(os.path.join(src, 'WebDriverAgentRunner-Runner.app/PlugIns/WebDriverAgentRunner.xctest.dSYM'), ignore_errors=True)
with zipfile.ZipFile('WebDriverAgent.ipa', 'w', zipfile.ZIP_DEFLATED) as z:
    for root, _, files in os.walk(src):
        for f in files:
            p = os.path.join(root, f)
            z.write(p, 'Payload/' + os.path.relpath(p, src).replace(os.sep, '/'))
"@

Write-Host "`n完成。下一步：用 Sideloadly 把 WebDriverAgent.ipa 签名安装到手机（见 README）。"
