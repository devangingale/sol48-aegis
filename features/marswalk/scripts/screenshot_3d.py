"""Take a real screenshot of the 3D page (headless Edge/Chrome via the DevTools protocol), for checking the look.

    .venv\\Scripts\\python scripts\\screenshot_3d.py out.png [url] [seconds]

Waits the given real time (default 70 s) so terrain and imagery tiles can load, then captures the window.
Uses ?timerloop=1 because headless browsers pause the animation timer Cesium normally draws with.
"""
import base64
import json
import os
import subprocess
import sys
import tempfile
import time
import urllib.request

import websocket   # pip install websocket-client (only needed for this check script)

EDGE = [r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Microsoft\Edge\Application\msedge.exe"]


def main(out, url="http://127.0.0.1:8000/test/cesium.html?timerloop=1", seconds=70, port=9333):
    exe = next(p for p in EDGE if os.path.exists(p))
    profile = tempfile.mkdtemp(prefix="marswalk_edge_")
    proc = subprocess.Popen([exe, "--headless=new", f"--remote-debugging-port={port}", f"--user-data-dir={profile}",
                             f"--remote-allow-origins=http://127.0.0.1:{port}",
                             "--use-angle=swiftshader", "--enable-unsafe-swiftshader", "--ignore-gpu-blocklist",
                             "--window-size=1500,900", "about:blank"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        for _ in range(60):
            try:
                tabs = json.load(urllib.request.urlopen(f"http://127.0.0.1:{port}/json"))
                page = next(t for t in tabs if t.get("type") == "page")
                break
            except Exception:
                time.sleep(0.5)
        ws = websocket.create_connection(page["webSocketDebuggerUrl"], timeout=120,
                                         origin=f"http://127.0.0.1:{port}")
        n = [0]

        def call(method, **params):
            n[0] += 1
            ws.send(json.dumps({"id": n[0], "method": method, "params": params}))
            while True:
                msg = json.loads(ws.recv())
                if msg.get("id") == n[0]:
                    return msg.get("result", {})

        call("Page.enable")
        call("Page.navigate", url=url)
        time.sleep(seconds)
        status = call("Runtime.evaluate", expression="document.getElementById('status').innerText")
        img = call("Page.captureScreenshot", format="png")
        open(out, "wb").write(base64.b64decode(img["data"]))
        print("saved", out, "| page status:", status.get("result", {}).get("value", "")[:200].replace("\n", " / "))
        ws.close()
    finally:
        proc.kill()


if __name__ == "__main__":
    a = sys.argv[1:]
    main(a[0], *(a[1:2] or []), *( [float(a[2])] if len(a) > 2 else []))
