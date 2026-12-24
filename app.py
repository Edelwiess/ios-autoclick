"""iPhone 自动对战 —— 图形界面。
双击桌面快捷方式运行（或 pythonw app.py）。
步骤：插上手机并解锁 → 点「连接手机」 → 设局数 → 「开始」/「停止」。
"""
import os
import queue
import socket
import subprocess
import sys
import threading
import time
import tkinter as tk
from tkinter import messagebox, scrolledtext

import requests

HERE = os.path.dirname(os.path.abspath(__file__))
os.chdir(HERE)
sys.path.insert(0, HERE)
IOS = os.path.join(HERE, "go-ios", "ios.exe")
PY = os.path.join(os.path.dirname(sys.executable), "python.exe")   # pythonw 启动时也用 python.exe 跑子命令
NOWIN = subprocess.CREATE_NO_WINDOW
ENV = {**os.environ, "ENABLE_GO_IOS_AGENT": "user", "PYTHONWARNINGS": "ignore"}


def port_open(port):
    with socket.socket() as s:
        s.settimeout(0.5)
        return s.connect_ex(("127.0.0.1", port)) == 0


def wda_ok():
    try:
        return requests.get("http://localhost:8100/status", timeout=3).ok
    except requests.RequestException:
        return False


def mjpeg_ok():
    """视频流真的有数据（端口在监听不代表转发有效）。"""
    try:
        with requests.get("http://localhost:9100", stream=True, timeout=3) as r:
            return r.ok and len(next(r.iter_content(1024), b"")) > 0
    except Exception:
        return False


class Wda:
    """负责：找手机 → 挂开发者镜像 → 启动 WDA → 转发 8100/9100 端口。"""

    def __init__(self, log):
        self.log, self.procs = log, []

    def run(self, *args, timeout=120):
        r = subprocess.run(args, capture_output=True, text=True, encoding="utf-8", errors="replace",
                           env=ENV, creationflags=NOWIN, timeout=timeout)
        return r.returncode, r.stdout + r.stderr

    def spawn(self, name, *args):
        f = open(os.path.join(HERE, f"{name}.log"), "w", encoding="utf-8")
        p = subprocess.Popen(args, stdout=f, stderr=subprocess.STDOUT, env=ENV, creationflags=NOWIN)
        self.procs.append(p)
        return p

    def kill_ios(self, pattern):
        """结束命令行匹配 pattern 的 ios.exe（包括上次程序被强关后遗留的进程）。"""
        cmd = ("Get-CimInstance Win32_Process -Filter \"Name='ios.exe'\" | "
               f"Where-Object CommandLine -match '{pattern}' | "
               "ForEach-Object { Stop-Process -Id $_.ProcessId -Force }")
        self.run("powershell", "-NoProfile", "-Command", cmd, timeout=30)

    def restart_forwards(self):
        # 手机重插/重连后，旧的转发进程端口还在监听，但已连不到手机，必须重建
        self.kill_ios("forward")
        self.spawn("fwd8100", IOS, "forward", "8100", "8100")
        self.spawn("fwd9100", IOS, "forward", "9100", "9100")

    def wait_ready(self, seconds, runwda=None):
        for _ in range(seconds):
            if wda_ok() and mjpeg_ok():
                return True
            if runwda and runwda.poll() is not None:
                return False
            time.sleep(1)
        return False

    def connect(self):
        if wda_ok() and mjpeg_ok():
            self.log("✓ WDA 已在运行，直接使用")
            return True
        _, out = self.run(IOS, "list")
        if '"deviceList":[]' in out.replace(" ", "") or "deviceList" not in out:
            self.log("没找到手机：请用数据线连接、解锁，并在手机上点“信任此电脑”")
            return False

        # 1) WDA 可能还活着，只是端口转发失效：先重建转发
        self.log("重建端口转发…")
        self.restart_forwards()
        if self.wait_ready(6):
            self.log("✓ 手机已连接")
            return True

        # 2) 重启 WDA
        _, out = self.run(IOS, "apps", "--list")
        bid = next((ln.split()[0] for ln in out.splitlines()
                    if "WebDriverAgentRunner" in ln or "xctrunner" in ln), None)
        if not bid:
            self.log("手机上没装 WebDriverAgent：请用 Sideloadly 安装 WebDriverAgent.ipa")
            return False
        self.kill_ios("runwda")
        self.log("挂载开发者镜像…")
        self.run(PY, "-m", "pymobiledevice3", "mounter", "auto-mount", timeout=300)
        self.log(f"启动 WDA ({bid})…")
        runwda = self.spawn("wda", IOS, "runwda", f"--bundleid={bid}", f"--testrunnerbundleid={bid}",
                            "--xctestconfig=WebDriverAgentRunner.xctest")
        time.sleep(3)
        self.restart_forwards()
        if self.wait_ready(60, runwda):
            self.log("✓ 手机已连接")
            return True

        tail = open(os.path.join(HERE, "wda.log"), encoding="utf-8", errors="replace").read()
        last = tail.strip().splitlines()[-1][:300] if tail.strip() else "(空)"
        if runwda.poll() is not None and ("Failed running WDA" in tail or "failed to launch" in tail):
            self.log("✗ WDA 启动被拒：可能是免费签名已过期（7 天），请用 Sideloadly 重新安装；"
                     "或证书未信任（设置→通用→VPN与设备管理）；或手机锁屏了。")
        else:
            self.log("✗ 连接超时：请确认手机已解锁、亮屏，然后再点一次「连接手机」。")
        self.log("WDA 日志末尾：" + last)
        return False

    def close(self):
        for p in self.procs:
            p.kill()
        self.procs.clear()


class App:
    def __init__(self, root):
        self.root = root
        root.title("iPhone 自动对战")
        root.geometry("560x520")
        self.q = queue.Queue()
        self.wda = Wda(self.qlog)
        self.bot = None
        self.stream = None
        self.stop_ev = threading.Event()

        f1 = tk.Frame(root, pady=6)
        f1.pack(fill="x", padx=10)
        self.conn_lbl = tk.Label(f1, text="● 未连接", fg="gray", font=("Microsoft YaHei", 11, "bold"))
        self.conn_lbl.pack(side="left")
        self.conn_btn = tk.Button(f1, text="连接手机", width=10, command=self.connect)
        self.conn_btn.pack(side="right")

        f2 = tk.Frame(root, pady=6)
        f2.pack(fill="x", padx=10)
        tk.Label(f2, text="局数：", font=("Microsoft YaHei", 11)).pack(side="left")
        self.n_var = tk.StringVar(value="10")
        tk.Spinbox(f2, from_=0, to=9999, width=6, textvariable=self.n_var,
                   font=("Microsoft YaHei", 11)).pack(side="left")
        tk.Label(f2, text="（0 = 不限）", fg="gray").pack(side="left")
        self.stop_btn = tk.Button(f2, text="■ 停止", width=8, state="disabled", command=self.stop)
        self.stop_btn.pack(side="right", padx=(6, 0))
        self.start_btn = tk.Button(f2, text="▶ 开始", width=8, state="disabled", fg="green",
                                   font=("Microsoft YaHei", 10, "bold"), command=self.start)
        self.start_btn.pack(side="right")

        self.prog = tk.Label(root, text="已完成 0 局", font=("Microsoft YaHei", 12), anchor="w")
        self.prog.pack(fill="x", padx=10)
        self.text = scrolledtext.ScrolledText(root, height=20, font=("Consolas", 10), state="disabled")
        self.text.pack(fill="both", expand=True, padx=10, pady=(4, 10))

        root.protocol("WM_DELETE_WINDOW", self.on_close)
        self.pump()
        self.qlog("插上手机并解锁，点「连接手机」。")
        if wda_ok() and mjpeg_ok():
            self.set_connected(True)

    # ---------- 日志 ----------
    def qlog(self, *a):
        line = time.strftime("%H:%M:%S ") + " ".join(str(x) for x in a)
        self.q.put(line)
        with open(os.path.join(HERE, "app.log"), "a", encoding="utf-8") as f:   # 日志同时写文件
            f.write(time.strftime("%m-%d ") + line + "\n")

    def pump(self):
        while not self.q.empty():
            line = self.q.get()
            self.text.config(state="normal")
            self.text.insert("end", line + "\n")
            self.text.see("end")
            self.text.config(state="disabled")
        if self.bot:
            self.prog.config(text=f"已完成 {self.bot.games} 局")
        self.root.after(200, self.pump)

    # ---------- 连接 ----------
    def set_connected(self, ok):
        self.conn_lbl.config(text="● 已连接" if ok else "● 未连接", fg="green" if ok else "gray")
        self.start_btn.config(state="normal" if ok else "disabled")
        self.conn_btn.config(state="normal")

    def connect(self):
        self.conn_btn.config(state="disabled")
        self.conn_lbl.config(text="● 连接中…", fg="orange")

        def work():
            try:
                ok = self.wda.connect()
            except Exception as e:
                self.qlog("连接出错:", e)
                ok = False
            self.root.after(0, self.set_connected, ok)
        threading.Thread(target=work, daemon=True).start()

    # ---------- 开始/停止 ----------
    def start(self):
        try:
            n = int(self.n_var.get())
        except ValueError:
            messagebox.showerror("局数", "请输入数字")
            return
        if not wda_ok():
            self.qlog("WDA 未响应，请重新点「连接手机」")
            self.set_connected(False)
            return
        self.stop_ev = threading.Event()
        self.start_btn.config(state="disabled")
        self.stop_btn.config(state="normal")
        self.qlog(f"开始，目标 {n if n else '不限'} 局（请停在游戏主界面）")

        def work():
            import bot
            try:
                if self.stream is None:          # 视频流只开一次，重复开始时复用
                    self.stream = bot.Stream()
                    self.stream.start()
                self.bot = bot.Bot(logger=self.qlog, stop=self.stop_ev, stream=self.stream)
                self.bot.run(n)
            except Exception as e:
                self.qlog("运行出错:", e)
            self.root.after(0, self.finished)
        threading.Thread(target=work, daemon=True).start()

    def stop(self):
        self.stop_ev.set()
        self.stop_btn.config(state="disabled")
        self.qlog("正在停止（等当前动作完成）…")

    def finished(self):
        self.start_btn.config(state="normal")
        self.stop_btn.config(state="disabled")

    def on_close(self):
        self.stop_ev.set()
        self.wda.close()
        self.root.destroy()


if __name__ == "__main__":
    root = tk.Tk()
    App(root)
    root.mainloop()
