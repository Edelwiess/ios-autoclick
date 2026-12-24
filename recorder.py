"""iPhone 投屏 + 示教录制窗口。需先运行 start-wda.ps1（含 8100 控制端口和 9100 视频流端口）。

在窗口里用鼠标操作手机：
  单击            = 点击
  按住不动 >0.5s  = 长按
  按住拖动        = 滑动/拖拽
下方输入框写备注，回车记录（如“这是结束回合按钮”）。
“标记画面”按钮：只记录当前画面，不点击。
录制结果在 recordings/<时间>/：events.jsonl + 每步截图（原图 + 标了点击位置的图）。
"""
import json
import os
import queue
import threading
import time
import tkinter as tk
from io import BytesIO

import requests
from PIL import Image, ImageDraw, ImageTk

import autoclick

WDA = autoclick.WDA
MJPEG = "http://localhost:9100"
PT_W, PT_H = 430, 932          # 屏幕逻辑尺寸（pt）
HERE = os.path.dirname(os.path.abspath(__file__))


class Stream(threading.Thread):
    """后台读取 WDA 的 MJPEG 视频流，保存最新一帧。"""

    def __init__(self):
        super().__init__(daemon=True)
        self.jpg = None
        self.seq = 0
        self.error = None

    def run(self):
        while True:
            try:
                r = requests.get(MJPEG, stream=True, timeout=10)
                buf = b""
                for chunk in r.iter_content(65536):
                    buf += chunk
                    while True:
                        a = buf.find(b"\xff\xd8")
                        b = buf.find(b"\xff\xd9", a + 2)
                        if a < 0 or b < 0:
                            break
                        self.jpg, buf = buf[a:b + 2], buf[b + 2:]
                        self.seq += 1
                        self.error = None
            except Exception as e:  # 断流后自动重连
                self.error = str(e)
                time.sleep(1)


class Actor(threading.Thread):
    """后台执行点击，避免卡住界面（WDA 每次点击约 0.4~1 秒）。"""

    def __init__(self, sid):
        super().__init__(daemon=True)
        self.sid, self.q, self.busy = sid, queue.Queue(), False

    def post(self, path, body):
        r = requests.post(f"{WDA}/session/{self.sid}{path}", json=body, timeout=30)
        if r.status_code != 200:
            print("WDA 错误:", r.text[:200])

    def run(self):
        while True:
            ev = self.q.get()
            self.busy = True
            try:
                if ev["type"] == "tap":
                    self.post("/wda/tap", {"x": ev["x"], "y": ev["y"]})
                elif ev["type"] == "longpress":
                    self.post("/wda/touchAndHold", {"x": ev["x"], "y": ev["y"], "duration": ev["duration"]})
                elif ev["type"] == "swipe":
                    self.post("/wda/dragfromtoforduration",
                              {"fromX": ev["x"], "fromY": ev["y"], "toX": ev["x2"], "toY": ev["y2"],
                               "duration": max(0.1, ev["duration"])})
            except Exception as e:
                print("执行失败:", e)
            self.busy = False


class App:
    def __init__(self, root):
        self.root = root
        root.title("iPhone 示教录制")
        sh = root.winfo_screenheight()
        self.h = int(sh * 0.72)
        self.w = int(self.h * PT_W / PT_H)
        self.k = self.w / PT_W          # 画布像素 / pt

        # 按钮栏放在顶部，避免窗口过高时被任务栏挡住
        bar = tk.Frame(root)
        bar.pack(fill="x")
        self.rec_btn = tk.Button(bar, text="● 开始录制", fg="red", font=("Microsoft YaHei", 11, "bold"),
                                 command=self.toggle)
        self.rec_btn.pack(side="left")
        tk.Button(bar, text="标记画面", command=self.mark).pack(side="left")
        tk.Label(bar, text=" 备注:").pack(side="left")
        self.note = tk.Entry(bar)
        self.note.pack(side="left", fill="x", expand=True)
        self.note.bind("<Return>", self.add_note)
        self.status = tk.Label(root, anchor="w", text="连接中…", wraplength=self.w)
        self.status.pack(fill="x")
        self.canvas = tk.Canvas(root, width=self.w, height=self.h, bg="black", highlightthickness=0, cursor="hand2")
        self.canvas.pack()
        self.img_id = self.canvas.create_image(0, 0, anchor="nw")
        root.geometry("+20+10")

        self.stream = Stream()
        self.stream.start()
        self.actor = Actor(autoclick.session_id())
        self.actor.start()
        self.rec_dir, self.events, self.t0 = None, 0, 0
        self.down = None
        self.marker = None
        self.shown_seq = -1

        self.canvas.bind("<ButtonPress-1>", self.on_down)
        self.canvas.bind("<ButtonRelease-1>", self.on_up)
        self.canvas.bind("<B1-Motion>", self.on_move)
        self.refresh()

    # ---------- 画面 ----------
    def refresh(self):
        s = self.stream
        if s.jpg and s.seq != self.shown_seq:
            self.shown_seq = s.seq
            im = Image.open(BytesIO(s.jpg)).resize((self.w, self.h), Image.BILINEAR)
            self.tkimg = ImageTk.PhotoImage(im)
            self.canvas.itemconfig(self.img_id, image=self.tkimg)
        rec = f"录制中：{self.events} 步  →  {self.rec_dir}" if self.rec_dir else "未录制（操作照常转发到手机）"
        busy = "  [执行中…]" if self.actor.busy else ""
        err = f"  视频流错误: {s.error}" if s.error else ""
        self.status.config(text=rec + busy + err)
        self.root.after(40, self.refresh)

    # ---------- 录制 ----------
    def toggle(self):
        if self.rec_dir:
            self.rec_dir = None
            self.rec_btn.config(text="● 开始录制")
        else:
            self.rec_dir = os.path.join(HERE, "recordings", time.strftime("%Y%m%d-%H%M%S"))
            os.makedirs(self.rec_dir)
            self.events, self.t0 = 0, time.time()
            self.rec_btn.config(text="■ 停止录制")

    def record(self, ev, jpg):
        if not self.rec_dir:
            return
        self.events += 1
        n = self.events
        ev = {"step": n, "t": round(time.time() - self.t0, 2), **ev}
        if jpg:
            name = f"{n:03d}.jpg"
            open(os.path.join(self.rec_dir, name), "wb").write(jpg)
            ev["img"] = name
            if "x" in ev:  # 另存一张标了操作位置的图，方便查看
                im = Image.open(BytesIO(jpg)).convert("RGB")
                sx, sy = im.width / PT_W, im.height / PT_H
                d = ImageDraw.Draw(im)
                x, y = ev["x"] * sx, ev["y"] * sy
                d.ellipse([x - 40, y - 40, x + 40, y + 40], outline="red", width=10)
                if "x2" in ev:
                    d.line([x, y, ev["x2"] * sx, ev["y2"] * sy], fill="red", width=10)
                im.save(os.path.join(self.rec_dir, f"{n:03d}_mark.jpg"), quality=80)
        with open(os.path.join(self.rec_dir, "events.jsonl"), "a", encoding="utf-8") as f:
            f.write(json.dumps(ev, ensure_ascii=False) + "\n")

    def mark(self):
        self.record({"type": "screen", "note": self.take_note()}, self.stream.jpg)

    def add_note(self, _=None):
        note = self.take_note()
        if note:
            self.record({"type": "note", "note": note}, None)

    def take_note(self):
        s = self.note.get().strip()
        self.note.delete(0, "end")
        return s

    # ---------- 鼠标 ----------
    def to_pt(self, e):
        return round(min(max(e.x, 0), self.w) / self.k, 1), round(min(max(e.y, 0), self.h) / self.k, 1)

    def on_down(self, e):
        self.down = (e.x, e.y, time.time(), self.stream.jpg)  # 记录按下瞬间的画面
        self.marker = self.canvas.create_oval(e.x - 8, e.y - 8, e.x + 8, e.y + 8, outline="red", width=3)

    def on_move(self, e):
        if self.down and self.marker:
            self.canvas.coords(self.marker, e.x - 8, e.y - 8, e.x + 8, e.y + 8)

    def on_up(self, e):
        if not self.down:
            return
        x0, y0, t0, jpg = self.down
        self.down = None
        self.canvas.delete(self.marker)
        dur = round(time.time() - t0, 2)
        sx, sy = round(x0 / self.k, 1), round(y0 / self.k, 1)
        ex, ey = self.to_pt(e)
        moved = abs(e.x - x0) + abs(e.y - y0) > 10
        if moved:
            ev = {"type": "swipe", "x": sx, "y": sy, "x2": ex, "y2": ey, "duration": dur}
        elif dur > 0.5:
            ev = {"type": "longpress", "x": sx, "y": sy, "duration": dur}
        else:
            ev = {"type": "tap", "x": sx, "y": sy}
        self.actor.q.put(ev)
        note = self.take_note()
        if note:
            ev = {**ev, "note": note}
        self.record(ev, jpg)
        # 屏幕上闪一下点击位置
        m = self.canvas.create_oval(x0 - 14, y0 - 14, x0 + 14, y0 + 14, outline="yellow", width=3)
        self.root.after(500, lambda: self.canvas.delete(m))


if __name__ == "__main__":
    try:
        requests.get(f"{WDA}/status", timeout=5)
    except requests.ConnectionError:
        raise SystemExit("连不上 WDA（localhost:8100），请先运行 start-wda.ps1")
    root = tk.Tk()
    App(root)
    root.mainloop()
