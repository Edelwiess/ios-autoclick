"""自动对战脚本：主界面点 Battle → 对战中随便出牌、技能好了就点 → 结算点 Confirm → 循环。
需先运行 start-wda.ps1（8100 控制 + 9100 视频流）。

用法：
  python bot.py            无限循环，Ctrl+C 停止
  python bot.py -n 5       打 5 局后停
  python bot.py --dry      只识别界面、打印状态，不点击（调试用）
"""
import argparse
import os
import random
import threading
import sys
import time

import cv2
import numpy as np
import requests

import autoclick
from recorder import Stream

HERE = os.path.dirname(os.path.abspath(__file__))
WDA = autoclick.WDA

# 坐标单位 pt（430 x 932）
HAND_SLOTS = [(190, 845), (255, 845), (325, 845), (392, 845)]   # 4 张手牌
DEPLOY = (265, 560)                                               # 出兵落点（中路前方）
SKILL = (129, 849)                                                # 左下角技能卡
SKILL_BOX_PX = (310, 2470, 465, 2625)                             # 技能卡区域（原图像素 x0,y0,x1,y1）
SKILL_READY_SAT = 45                                              # 饱和度 > 此值 = 技能就绪（彩色）
SKILL_COOLDOWN = 8                                                # 点完技能后多少秒内不再点
PREBATTLE_GRACE = 45                                              # 点 Battle 后多少秒内的未知界面算开战过场（VS、地图介绍）
UNKNOWN_LIMIT = 90                                               # 连续这么多秒认不出界面就停

# 模板：(文件, 期望位置附近的搜索区域 px x0,y0,x1,y1, 阈值)
TEMPLATES = {
    "confirm": ("confirm.png", (300, 2150, 1000, 2600), 0.85),
    "close":   ("close.png", (200, 2300, 1100, 2796), 0.85),     # 各种全屏弹窗底部的 Close
    "home":    ("battle.png", (200, 1700, 1100, 2150), 0.85),
    "loading": ("loading.png", (100, 1100, 1190, 1700), 0.85),   # “The battle will begin soon!”
    "battle":  ("chat.png", (0, 2150, 300, 2450), 0.9),
}


def log(*a):
    print(time.strftime("%H:%M:%S"), *a, flush=True)


class Bot:
    def __init__(self, dry=False, logger=log, stop=None, snap=False, stream=None):
        self.dry = dry
        self.log = logger
        self.stop = stop or threading.Event()   # 外部 set() 即可停止
        self.snap = snap                         # 对战中每 15 秒存调试截图
        self.games = 0
        self.tpl = {k: (cv2.imread(os.path.join(HERE, "templates", f), 0), box, th)
                    for k, (f, box, th) in TEMPLATES.items()}
        self.stream = stream
        if self.stream is None:
            self.stream = Stream()
            self.stream.start()
        self.sid = None if dry else autoclick.session_id()
        self.slot = 0
        self.skill_tries = 0
        self.last_snap = 0
        self.snap_dir = os.path.join(HERE, "debug", time.strftime("%Y%m%d-%H%M%S"))

    # ---------- 画面 ----------
    def frame(self):
        for _ in range(100):
            if self.stream.jpg:
                return cv2.imdecode(np.frombuffer(self.stream.jpg, np.uint8), cv2.IMREAD_COLOR)
            time.sleep(0.1)
        raise RuntimeError(f"拿不到视频流（localhost:9100）：{self.stream.error}")

    def detect(self, img):
        gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
        k = img.shape[1] / 430   # 像素/pt
        for name, (t, (x0, y0, x1, y1), th) in self.tpl.items():
            roi = gray[y0:y1, x0:x1]
            _, score, _, loc = cv2.minMaxLoc(cv2.matchTemplate(roi, t, cv2.TM_CCOEFF_NORMED))
            if score >= th:
                cx = (x0 + loc[0] + t.shape[1] / 2) / k
                cy = (y0 + loc[1] + t.shape[0] / 2) / k
                return name, (round(cx, 1), round(cy, 1)), score
        return None, None, 0

    def skill_ready(self, img):
        x0, y0, x1, y1 = SKILL_BOX_PX
        sat = cv2.cvtColor(img[y0:y1, x0:x1], cv2.COLOR_BGR2HSV)[..., 1].mean()
        return sat > SKILL_READY_SAT

    # ---------- 操作 ----------
    def post(self, path, body):
        if self.dry:
            return
        r = requests.post(f"{WDA}/session/{self.sid}{path}", json=body, timeout=30)
        if r.status_code != 200:
            self.log("WDA 错误:", r.text[:200])

    def tap(self, x, y):
        self.post("/wda/tap", {"x": x, "y": y})

    def drag(self, a, b):
        self.post("/wda/dragfromtoforduration",
                  {"fromX": a[0], "fromY": a[1], "toX": b[0], "toY": b[1], "duration": 0.1})

    # ---------- 主循环 ----------
    def wait(self, sec):
        self.stop.wait(sec)

    def run(self, max_games):
        last_known, last_state, unknown_saved = time.time(), None, False
        grace_until = 0   # 开战过场宽限期截止时间
        while not self.stop.is_set():
            img = self.frame()
            state, pos, score = self.detect(img)
            if state != last_state:
                self.log(f"界面: {state or '未知'}" + (f"  ({score:.2f})" if state else ""))
                last_state = state

            if state is None and time.time() < grace_until:
                state = "loading"   # 开战前的 VS / 地图介绍等过场，图案每局不同，按时间窗口判定
            if state:
                last_known, unknown_saved = time.time(), False
            elif not unknown_saved and time.time() - last_known > 10:
                p = os.path.join(HERE, f"unknown_{time.strftime('%H%M%S')}.jpg")
                cv2.imwrite(p, img)   # 未知界面停留 10 秒先存一张，方便排查
                self.log(f"未知界面已截图: {os.path.basename(p)}")
                unknown_saved = True
            elif time.time() - last_known > UNKNOWN_LIMIT:
                p = os.path.join(HERE, f"unknown_{time.strftime('%H%M%S')}.jpg")
                cv2.imwrite(p, img)
                self.log(f"{UNKNOWN_LIMIT} 秒没认出界面，已保存截图 {p}，停止。")
                return

            if state == "home":
                if max_games and self.games >= max_games:
                    self.log(f"已打完 {self.games} 局，停止。")
                    return
                self.log(f"开始第 {self.games + 1} 局")
                self.tap(*pos)
                grace_until = time.time() + PREBATTLE_GRACE
                self.wait(3)
            elif state == "loading":
                self.wait(1)
            elif state == "close":
                self.log("关闭弹窗")
                self.tap(*pos)
                self.wait(2)
            elif state == "confirm":
                self.games += 1
                self.log(f"第 {self.games} 局结束，点 Confirm")
                self.tap(*pos)
                self.wait(3)
            elif state == "battle":
                grace_until = 0
                if self.snap and time.time() - self.last_snap > 15:   # 调试截图
                    os.makedirs(self.snap_dir, exist_ok=True)
                    cv2.imwrite(os.path.join(self.snap_dir, time.strftime("%H%M%S") + ".jpg"), img)
                    self.last_snap = time.time()
                dst = (DEPLOY[0] + random.uniform(-25, 25), DEPLOY[1] + random.uniform(-40, 40))
                # 技能卡点一下就放；放完卡面可能仍是彩色，所以点完冷却 SKILL_COOLDOWN 秒再判断
                if self.skill_ready(img) and time.time() - self.skill_tries > SKILL_COOLDOWN:
                    self.log("技能就绪，点技能")
                    self.tap(*SKILL)
                    self.skill_tries = time.time()
                else:
                    src = HAND_SLOTS[self.slot % len(HAND_SLOTS)]
                    self.slot += 1
                    self.drag(src, dst)
                if self.dry:
                    self.wait(1)
            else:
                self.wait(0.5)
        self.log("已停止")


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("-n", "--games", type=int, default=0, help="打几局后停，0=无限")
    p.add_argument("--snap", action="store_true", help="对战中每 15 秒存调试截图")
    p.add_argument("--dry", action="store_true", help="只识别不点击")
    a = p.parse_args()
    try:
        requests.get(f"{WDA}/status", timeout=5)
    except requests.ConnectionError:
        sys.exit("连不上 WDA（localhost:8100），请先运行 start-wda.ps1")
    try:
        Bot(a.dry, snap=a.snap).run(a.games)
    except KeyboardInterrupt:
        log("手动停止")


if __name__ == "__main__":
    main()

