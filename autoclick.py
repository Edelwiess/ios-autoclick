"""iPhone 连点器（通过 WebDriverAgent）。需先运行 start-wda.ps1。

坐标单位是“点(pt)”而不是像素：iPhone 15 Pro Max 屏幕 = 430 x 932 pt（像素 ÷ 3）。

用法：
  python autoclick.py shot                     截图保存为 screen.png，并打印屏幕尺寸(pt)，用来找坐标
  python autoclick.py tap X Y                  在 (X,Y) 连点，默认间隔 0.1s，Ctrl+C 停止
  python autoclick.py tap X Y -i 0.05 -n 500   间隔 0.05s，点 500 次
  （默认把 20 次点击打包成一个请求，约 2.5 次/秒；--simple 用单次 tap 接口，约 1 次/秒）
  python autoclick.py seq "100,200" "300,400"  按顺序循环点多个位置
"""
import argparse
import base64
import sys
import time

import requests

WDA = "http://localhost:8100"


def session_id():
    caps = {"shouldWaitForQuiescence": False, "waitForQuiescence": False,
            "waitForIdleTimeout": 0, "animationCoolOffTimeout": 0}
    r = requests.post(f"{WDA}/session",
                      json={"capabilities": {"alwaysMatch": caps}, "desiredCapabilities": caps},
                      timeout=30).json()
    sid = r.get("sessionId") or r["value"]["sessionId"]
    # 关闭“等待界面空闲”，否则每次点击都要等动画结束，速度只有 ~1 次/秒
    requests.post(f"{WDA}/session/{sid}/appium/settings",
                  json={"settings": {"waitForIdleTimeout": 0, "animationCoolOffTimeout": 0,
                                     "snapshotTimeout": 1}}, timeout=30)
    return sid


def actions(sid, points, hold=0.03, gap=0.03):
    """用 W3C actions 一次请求执行多次点击。"""
    seq = []
    for x, y in points:
        seq += [
            {"type": "pointerMove", "duration": 0, "x": x, "y": y},
            {"type": "pointerDown", "button": 0},
            {"type": "pause", "duration": int(hold * 1000)},
            {"type": "pointerUp", "button": 0},
            {"type": "pause", "duration": int(gap * 1000)},
        ]
    body = {"actions": [{"type": "pointer", "id": "finger1",
                         "parameters": {"pointerType": "touch"}, "actions": seq}]}
    r = requests.post(f"{WDA}/session/{sid}/actions", json=body, timeout=60)
    if r.status_code != 200:
        raise RuntimeError(r.text[:300])


def tap(sid, x, y):
    r = requests.post(f"{WDA}/session/{sid}/wda/tap", json={"x": x, "y": y}, timeout=30)
    if r.status_code != 200:
        raise RuntimeError(r.text[:300])


def cmd_shot(_):
    png = base64.b64decode(requests.get(f"{WDA}/screenshot", timeout=30).json()["value"])
    open("screen.png", "wb").write(png)
    size = requests.get(f"{WDA}/session/{session_id()}/window/size", timeout=30).json()["value"]
    print(f"已保存 screen.png；屏幕 {size['width']} x {size['height']} pt（截图像素 ÷ 3 = pt）")


def run_loop(points, a):
    sid = session_id()
    done, t0 = 0, time.time()
    print("开始连点，Ctrl+C 停止")
    try:
        while a.count == 0 or done < a.count:
            if not a.simple:
                batch = [points[(done + k) % len(points)] for k in range(20)]
                if a.count:
                    batch = batch[: a.count - done]
                actions(sid, batch, gap=a.interval)
                done += len(batch)
            else:
                tap(sid, *points[done % len(points)])
                done += 1
                time.sleep(a.interval)
            print(f"\r已点击 {done} 次，{done / (time.time() - t0):.1f} 次/秒", end="")
    except KeyboardInterrupt:
        pass
    print(f"\n结束，共 {done} 次")


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sp = p.add_subparsers(dest="cmd", required=True)
    sp.add_parser("shot")
    for name in ("tap", "seq"):
        q = sp.add_parser(name)
        if name == "tap":
            q.add_argument("x", type=float)
            q.add_argument("y", type=float)
        else:
            q.add_argument("points", nargs="+", help='"x,y" ...')
        q.add_argument("-i", "--interval", type=float, default=0.0, help="间隔秒数")
        q.add_argument("-n", "--count", type=int, default=0, help="次数，0=无限")
        q.add_argument("--simple", action="store_true", help="逐次调用 /wda/tap（更慢）")
    a = p.parse_args()
    try:
        if a.cmd == "shot":
            cmd_shot(a)
        else:
            pts = [(a.x, a.y)] if a.cmd == "tap" else [tuple(map(float, s.split(","))) for s in a.points]
            run_loop(pts, a)
    except requests.ConnectionError:
        sys.exit("连不上 WDA（localhost:8100），请先运行 start-wda.ps1")


if __name__ == "__main__":
    main()


