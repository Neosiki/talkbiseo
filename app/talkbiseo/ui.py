# -*- coding: utf-8 -*-
"""트레이 아이콘 + 수집 중 작은 띠."""
import threading
import webbrowser

from . import collector


def icon_image(size=64):
    from PIL import Image, ImageDraw, ImageFont
    im = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    d.rounded_rectangle((2, 2, size - 3, size - 3), radius=14, fill=(255, 230, 0, 255), outline=(17, 17, 17, 255), width=3)
    try:
        f = ImageFont.truetype("malgunbd.ttf", int(size * 0.5))
    except OSError:
        f = ImageFont.load_default()
    d.text((size / 2, size / 2), "톡", font=f, fill=(17, 17, 17, 255), anchor="mm")
    return im


def overlay_loop():
    """화면 위쪽 가운데 '수집 중 · 멈춤' 띠. 포커스를 가져가지 않는다."""
    import tkinter as tk
    import win32con
    import win32gui
    root = tk.Tk()
    root.overrideredirect(True)
    root.attributes("-topmost", True)
    root.configure(bg="#111111")
    lab = tk.Label(root, text="톡비서 수집 중", fg="#ffffff", bg="#111111", font=("Malgun Gothic", 10), padx=10, pady=5)
    lab.pack(side="left")
    btn = tk.Button(root, text="멈춤", command=lambda: collector.request_stop("멈춤 버튼"), bg="#ffe600", fg="#111111",
                    relief="flat", font=("Malgun Gothic", 10, "bold"), padx=10, cursor="hand2")
    btn.pack(side="left", padx=(0, 4), pady=3)
    root.withdraw()
    state = {"shown": False, "styled": False}

    def tick():
        s = collector.STATE
        if s.running:
            lab.config(text=f"톡비서 수집 중 · {s.phase or '준비'}  (마우스·키보드를 쓰면 바로 멈춥니다)")
            if not state["shown"]:
                root.deiconify()
                root.update_idletasks()
                w = root.winfo_reqwidth()
                root.geometry(f"+{(root.winfo_screenwidth() - w) // 2}+0")
                state["shown"] = True
                if not state["styled"]:
                    try:
                        h = win32gui.GetParent(root.winfo_id()) or root.winfo_id()
                        ex = win32gui.GetWindowLong(h, win32con.GWL_EXSTYLE)
                        win32gui.SetWindowLong(h, win32con.GWL_EXSTYLE, ex | win32con.WS_EX_NOACTIVATE | win32con.WS_EX_TOOLWINDOW)
                    except Exception:
                        pass
                    state["styled"] = True
        elif state["shown"]:
            root.withdraw()
            state["shown"] = False
        root.after(500, tick)

    tick()
    root.mainloop()


def run_tray(port, on_quit):
    import pystray
    url = f"http://127.0.0.1:{port}/"

    def open_(icon=None, item=None):
        webbrowser.open(url)

    def collect(icon, item):
        if not collector.STATE.running:
            threading.Thread(target=collector.run, kwargs={"trigger": "지금 수집"}, daemon=True).start()

    def toggle(icon, item):
        collector.STATE.paused = not collector.STATE.paused
        if collector.STATE.paused and collector.STATE.running:
            collector.request_stop("일시정지")

    def quit_(icon, item):
        collector.request_stop("종료")
        icon.stop()
        on_quit()

    menu = pystray.Menu(
        pystray.MenuItem("화면 열기", open_, default=True),
        pystray.MenuItem("지금 수집", collect, enabled=lambda i: not collector.STATE.running),
        pystray.MenuItem(lambda i: "다시 시작" if collector.STATE.paused else "일시정지", toggle),
        pystray.MenuItem("종료", quit_),
    )
    icon = pystray.Icon("talkbiseo", icon_image(), "톡비서", menu)
    icon.run()
