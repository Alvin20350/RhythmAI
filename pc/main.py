"""RhythmAI - 音游自动打歌助手（图形界面入口）

用法
----
    python main.py               正常启动
    python main.py --model x.onnx   临时换用其它模型

用户只需要三步：
    1. 打开游戏，进音游模式
    2. 点「连接手机」（USB 插好、手机开 USB 调试）
    3. 点「开始自动打歌」
"""

from __future__ import annotations

import argparse
import ctypes
import queue
import sys
import threading
import tkinter as tk
from pathlib import Path
from tkinter import messagebox, ttk

BASE_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(BASE_DIR))

from core.adb import AdbHelper                      # noqa: E402
from core.config import Config                      # noqa: E402
from core.engine import Engine                      # noqa: E402

APP_NAME = "RhythmAI"
APP_VERSION = "1.0.0"
CONFIG_PATH = BASE_DIR / "config.json"


class App:
    def __init__(self, root: tk.Tk, cfg: Config, log_queue: queue.Queue):
        self.root = root
        self.cfg = cfg
        self.logq = log_queue
        self.engine: Engine | None = None
        self.adb = AdbHelper(remote_port=cfg.bridge.port, local_port=cfg.bridge.port)
        self._build_ui()
        self.root.after(300, self._tick)

    # ------------------------------------------------------------------ #
    def _build_ui(self) -> None:
        self.root.title(f"{APP_NAME} v{APP_VERSION}")
        self.root.geometry("520x430")
        self.root.minsize(480, 400)

        style = ttk.Style()
        try:
            style.theme_use("vista")
        except tk.TclError:
            pass

        head = ttk.Frame(self.root, padding=(16, 14, 16, 6))
        head.pack(fill="x")
        ttk.Label(head, text=APP_NAME, font=("Microsoft YaHei UI", 16, "bold")).pack(side="left")
        ttk.Label(head, text=f"v{APP_VERSION}", foreground="#888").pack(side="left", padx=(8, 0))

        # --- 三行状态 ---
        box = ttk.LabelFrame(self.root, text=" 运行状态 ", padding=(14, 10))
        box.pack(fill="x", padx=16, pady=(4, 8))

        self.lbl_game = self._status_row(box, "① 游戏窗口")
        self.lbl_phone = self._status_row(box, "② 手机连接")
        self.lbl_model = self._status_row(box, "③ 模型")
        self.lbl_play = self._status_row(box, "④ 打歌状态")

        # --- 按钮 ---
        btns = ttk.Frame(self.root, padding=(16, 4))
        btns.pack(fill="x")
        self.btn_connect = ttk.Button(btns, text="连接手机", command=self.on_connect)
        self.btn_connect.pack(side="left")
        self.btn_start = ttk.Button(btns, text="开始自动打歌", command=self.on_start)
        self.btn_start.pack(side="left", padx=8)
        self.btn_stop = ttk.Button(btns, text="停止", command=self.on_stop, state="disabled")
        self.btn_stop.pack(side="left")

        # --- 提示 / 日志 ---
        info = ttk.LabelFrame(self.root, text=" 提示 ", padding=(12, 8))
        info.pack(fill="both", expand=True, padx=16, pady=(6, 8))
        self.txt = tk.Text(info, height=9, wrap="word", state="disabled",
                           font=("Consolas", 9), bg="#f7f7f7", relief="flat")
        self.txt.pack(fill="both", expand=True, side="left")
        sb = ttk.Scrollbar(info, command=self.txt.yview)
        sb.pack(side="right", fill="y")
        self.txt.configure(yscrollcommand=sb.set)

        foot = ttk.Frame(self.root, padding=(16, 0, 16, 12))
        foot.pack(fill="x")
        ttk.Button(foot, text="设置", command=self.on_settings).pack(side="left")
        ttk.Button(foot, text="使用帮助", command=self.on_help).pack(side="left", padx=8)
        ttk.Label(foot, text="仅供学习交流，请自行评估风险",
                  foreground="#999").pack(side="right")

        self._log("欢迎使用。步骤：打开游戏 → 连接手机 → 开始自动打歌。")
        self._log("首次使用请先看「使用帮助」。")

    def _status_row(self, parent, label: str) -> ttk.Label:
        row = ttk.Frame(parent)
        row.pack(fill="x", pady=2)
        ttk.Label(row, text=label, width=12).pack(side="left")
        v = ttk.Label(row, text="—", foreground="#999")
        v.pack(side="left")
        return v

    # ------------------------------------------------------------------ #
    def _log(self, msg: str) -> None:
        self.txt.configure(state="normal")
        self.txt.insert("end", msg + "\n")
        self.txt.see("end")
        self.txt.configure(state="disabled")

    def _drain_logs(self) -> None:
        while True:
            try:
                self._log(self.logq.get_nowait())
            except queue.Empty:
                break

    def _set_dot(self, lbl: ttk.Label, ok: bool | None, text: str) -> None:
        if ok is True:
            lbl.configure(text=f"● {text}", foreground="#1a8f3c")
        elif ok is False:
            lbl.configure(text=f"● {text}", foreground="#c0392b")
        else:
            lbl.configure(text=f"● {text}", foreground="#999")

    # ------------------------------------------------------------------ #
    def _tick(self) -> None:
        self._drain_logs()
        if self.engine is not None:
            st = self.engine.status()
            self._set_dot(self.lbl_game,
                          True if (st.game_found and not st.minimized) else
                          (False if st.error else None),
                          "已检测到，窗口正常" if st.game_found and not st.minimized
                          else "未检测到游戏窗口")
            if st.game_found and st.occluded:
                self.lbl_game.configure(text="● 窗口被遮挡！请移开其它窗口",
                                        foreground="#e67e22")
            conn = st.phone_connected
            self._set_dot(self.lbl_phone, conn if st.running else None,
                          "已连接" if conn else ("等待手机连接…" if st.running else "未连接"))
            self._set_dot(self.lbl_model, st.model_loaded if st.running else None,
                          "已加载" if st.model_loaded else "未加载")
            if st.phase == "playing":
                txt = f"打歌中（第 {st.episode} 局）"
            elif st.phase == "waiting":
                txt = "等待重开…"
            else:
                txt = "待机"
            if st.running and st.fps:
                txt += (f"   {st.fps:.0f} fps / 推理 {st.infer_fps:.0f} Hz"
                        f" / {st.infer_ms:.1f}ms")
            self._set_dot(self.lbl_play, True if st.phase == "playing" else None, txt)

            if st.error:
                self._log(f"[错误] {st.error}")
                self._set_buttons(running=False)
                self.engine = None
        self.root.after(300, self._tick)

    def _set_buttons(self, running: bool) -> None:
        self.btn_start.configure(state="disabled" if running else "normal")
        self.btn_stop.configure(state="normal" if running else "disabled")
        self.btn_connect.configure(state="disabled" if running else "normal")

    # ------------------------------------------------------------------ #
    def on_connect(self) -> None:
        if self.cfg.connection == "wifi":
            messagebox.showinfo("WiFi 模式",
                                f"请在手机 App 里填写电脑地址：\n\n"
                                f"{self._local_ip()}:{self.cfg.bridge.port}\n\n"
                                f"并确保手机和电脑在同一个 WiFi 下。")
            return
        self._log("正在连接手机…")
        ok, msg = self.adb.ensure_tunnel()
        self._log(("[成功] " if ok else "[失败] ") + msg)
        if not ok:
            messagebox.showwarning("连接失败", msg)

    def _local_ip(self) -> str:
        import socket as s
        try:
            sock = s.socket(s.AF_INET, s.SOCK_DGRAM)
            sock.connect(("8.8.8.8", 80))
            ip = sock.getsockname()[0]
            sock.close()
            return ip
        except Exception:
            return "127.0.0.1"

    def on_start(self) -> None:
        self._log("启动引擎…")
        self.engine = Engine(self.cfg, BASE_DIR, log=lambda m: self.logq.put(m))
        self.engine.start()
        self._set_buttons(running=True)

    def on_stop(self) -> None:
        if self.engine:
            self._log("正在停止…")
            self.engine.stop()
            self.engine = None
        self._set_buttons(running=False)

    # ------------------------------------------------------------------ #
    def on_settings(self) -> None:
        win = tk.Toplevel(self.root)
        win.title("设置")
        win.geometry("420x300")
        win.transient(self.root)
        win.grab_set()

        frm = ttk.Frame(win, padding=16)
        frm.pack(fill="both", expand=True)

        rows = [
            ("游戏进程名", "game_exe", str),
            ("模型文件", "model", str),
            ("按下阈值 (high)", "decoder.high", float),
            ("松开阈值 (low)", "decoder.low", float),
            ("最短保持帧数", "decoder.min_hold", int),
            ("心跳频率 Hz", "bridge.hz", float),
            ("打完自动重开", "episode.auto_restart", bool),
        ]
        entries = {}
        for i, (label, path, typ) in enumerate(rows):
            ttk.Label(frm, text=label).grid(row=i, column=0, sticky="w", pady=4)
            cur = self.cfg
            for part in path.split("."):
                cur = getattr(cur, part)
            if typ is bool:
                var = tk.BooleanVar(value=bool(cur))
                ttk.Checkbutton(frm, variable=var).grid(row=i, column=1, sticky="w")
                entries[path] = (var, typ)
            else:
                var = tk.StringVar(value=str(cur))
                ttk.Entry(frm, textvariable=var, width=28).grid(row=i, column=1, sticky="w")
                entries[path] = (var, typ)

        def save():
            for path, (var, typ) in entries.items():
                val = var.get()
                if typ is bool:
                    pass
                elif typ is float:
                    val = float(val)
                elif typ is int:
                    val = int(val)
                obj = self.cfg
                parts = path.split(".")
                for p in parts[:-1]:
                    obj = getattr(obj, p)
                setattr(obj, parts[-1], val)
            self.cfg.save(CONFIG_PATH)
            self._log("[设置] 已保存，重新开始后生效")
            win.destroy()

        ttk.Button(frm, text="保存", command=save).grid(row=len(rows), column=0, pady=12)
        ttk.Button(frm, text="取消", command=win.destroy).grid(row=len(rows), column=1, sticky="w")

    def on_help(self) -> None:
        text = (
            "【使用步骤】\n"
            "1. 打开游戏，进入音游模式\n"
            "2. 点「连接手机」（首次需要开启 USB 调试，见下）\n"
            "3. 点「开始自动打歌」，游戏里开始一首曲子\n\n"
            "【手机准备】\n"
            "· 安装 RhythmHID 并打开\n"
            "· 在手机蓝牙设置里与电脑配对\n"
            "· 设置 → 关于手机 → 连点版本号 7 次\n"
            "   → 开发者选项 → 打开「USB 调试」\n"
            "· 用数据线连接电脑，手机上点「允许调试」\n\n"
            "【常见问题】\n"
            "· 成绩很低：检查游戏窗口是否被其它窗口遮挡\n"
            "· 按键没反应：确认手机 App 里 HID 和 TCP 都是绿灯\n"
            "· 中途停止：检查数据线是否松动\n\n"
            "【注意】\n"
            "本工具通过蓝牙 HID 发送按键，在系统看来等同于真实键盘。\n"
            "但任何第三方工具都存在违反游戏条款的风险，请自行评估，建议用小号。"
        )
        win = tk.Toplevel(self.root)
        win.title("使用帮助")
        win.geometry("520x460")
        t = tk.Text(win, wrap="word", padx=14, pady=12, font=("Microsoft YaHei UI", 10))
        t.pack(fill="both", expand=True)
        t.insert("1.0", text)
        t.configure(state="disabled")

    def on_close(self) -> None:
        if self.engine:
            self.engine.stop()
        # 不主动删除 adb 隧道：删掉后其它工具（比如录制脚本）会连不上手机，
        # 而残留的映射对系统无害，下次连接会覆盖。
        self.root.destroy()


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", default=None, help="临时指定 ONNX 模型")
    ap.add_argument("--config", default=None)
    args = ap.parse_args()

    # 高 DPI 支持（Windows）
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        pass

    cfg_path = Path(args.config) if args.config else CONFIG_PATH
    cfg = Config.load(cfg_path)
    if args.model:
        cfg.model = args.model

    logq: queue.Queue = queue.Queue()
    root = tk.Tk()
    app = App(root, cfg, logq)
    root.protocol("WM_DELETE_WINDOW", app.on_close)
    root.mainloop()


if __name__ == "__main__":
    main()

