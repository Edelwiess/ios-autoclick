# ios-autoclick

在 **Windows** 上通过 USB 控制 iPhone：连点、投屏示教录制、基于图像识别的游戏自动化。
免越狱、无需 Mac / Xcode，底层是 [WebDriverAgent](https://github.com/appium/WebDriverAgent) + [go-ios](https://github.com/danielpaulus/go-ios) + [pymobiledevice3](https://github.com/doronz88/pymobiledevice3)。

| 文件 | 作用 |
|---|---|
| `app.py` | 图形界面：连接手机、设置局数、开始 / 停止自动对战 |
| `bot.py` | 自动对战逻辑（模板匹配识别界面 → 出牌 / 放技能 / 结算） |
| `recorder.py` | 投屏 + 示教录制窗口：鼠标操作手机，记录每步坐标和截图 |
| `autoclick.py` | 命令行连点器 / 截图 |
| `start-wda.ps1` | 命令行方式启动 WDA 并转发端口（app.py 已内置同样流程） |
| `templates/` | 界面识别用的按钮截图 |

> `bot.py` 和 `templates/` 针对某款实时卡牌对战游戏、430×932 pt 屏幕（6.7 寸机型）编写，换游戏或机型需重新录制和截取模板。

## 环境要求

- Windows 10/11，Python 3.10+
- Apple 驱动（安装 iTunes 或 Apple Devices 即可，需有 *Apple Mobile Device Service*）
- iPhone，iOS 17+ 已验证到 iOS 26
- 一个 Apple ID（免费即可）用于给 WDA 签名

## 安装

```powershell
.\setup.ps1
```

会安装 Python 依赖、下载 go-ios、下载 Appium 预编译的 WDA 并打包成 `WebDriverAgent.ipa`。

然后：

1. **签名安装 WDA**：安装 [Sideloadly](https://sideloadly.io)，把 `WebDriverAgent.ipa` 拖进去，选手机、填 Apple ID，点 Start。
2. **打开开发者模式**：手机上点一下 WebDriverAgentRunner 图标（会白屏/闪退，正常），然后 设置 → 隐私与安全性 → 最底部「开发者模式」→ 打开 → 重启后确认。
3. **信任证书**：设置 → 通用 → VPN与设备管理 → 信任你的 Apple ID。

> 免费 Apple ID 的签名 **7 天过期**，到期后用 Sideloadly 重装一次即可。

## 使用

```powershell
pythonw app.py          # 图形界面：连接手机 → 设局数 → 开始
python recorder.py      # 示教录制（需先连接）
python autoclick.py shot
python autoclick.py tap 215 500 -n 100
```

坐标单位是 pt（截图像素 ÷ 3）。

## 已知限制 / 踩坑

- WDA 在 iOS 26 上合成触摸约 400 ms/次，坐标连点上限约 **2.5 次/秒**；更快需要硬件方案（如 ESP32 模拟蓝牙鼠标）。
- `pymobiledevice3 amfi reveal-developer-mode` / `ios devmode reveal` 在 iOS 26 上失败，需先侧载应用让开发者模式开关出现。
- go-ios `image auto` 不认 Apple TSS 证书，开发者镜像改用 `pymobiledevice3 mounter auto-mount` 挂载。
- WDA 启动报 `launch failed (Error code: 2)`：证书未信任、签名过期或手机锁屏。
- 不要把脚本命名为 `click.py`，会遮蔽 `click` 库导致 pymobiledevice3 崩溃。

## 隐私

`.gitignore` 采用白名单，截图、录制、日志、配对文件（含设备 UDID、Apple 团队 ID、账号画面）都不会被提交。

## 免责声明

仅供学习自动化测试技术。在线游戏使用脚本可能违反其用户协议并导致封号，风险自负。
