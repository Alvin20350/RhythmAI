"""主引擎：采集 -> 推理 -> 解码 -> 发送，含回合状态机。

设计要点
--------
1. 跑在独立线程里，界面线程只读 status()，互不阻塞。
2. 只要游戏不在前台就发全 0，绝不把按键漏到别的窗口。
3. 窗口被遮挡时同样停发，并在状态里报告（用户最常见的"为什么打得差"）。
4. 回合状态机：判定线出现=开始，消失 N 秒=结束，结束自动 F5 重开；
   F5 多次无效才按 ESC 回大厅。
5. 退出/异常时一定发一次"全部松开"，不留下卡键。
"""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from . import win
from .bridge import Bridge, Ticker
from .capture import Capture, preprocess
from .config import Config
from .decoder import KeyDecoder, states_to_mask
from .model import Predictor
from .state import looks_like_gameplay


@dataclass
class Status:
    running: bool = False
    game_found: bool = False
    minimized: bool = False
    foreground: bool = False
    occluded: bool = False
    phone_connected: bool = False
    model_loaded: bool = False
    episode: int = 0
    phase: str = "idle"          # idle / playing / waiting
    fps: float = 0.0          # 控制循环频率
    infer_fps: float = 0.0    # 推理频率
    infer_ms: float = 0.0
    message: str = ""
    error: str = ""


class Engine:
    def __init__(self, cfg: Config, base_dir: str | Path, log=print):
        self.cfg = cfg
        self.base_dir = Path(base_dir)
        self.log = log
        self._status = Status()
        self._lock = threading.Lock()
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()
        self._bridge: Bridge | None = None
        self._ticker: Ticker | None = None
        self._device = None

    # ------------------------------------------------------------------ #
    def status(self) -> Status:
        with self._lock:
            return Status(**self._status.__dict__)

    def _set(self, **kw) -> None:
        with self._lock:
            for k, v in kw.items():
                setattr(self._status, k, v)

    # ------------------------------------------------------------------ #
    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def stop(self, timeout: float = 3.0) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=timeout)

    # ------------------------------------------------------------------ #
    def _run(self) -> None:
        cfg = self.cfg
        self._set(running=True, error="", message="正在初始化…")

        # --- 模型 ---
        try:
            model_path = cfg.resolve_model(self.base_dir)
            if not model_path.exists():
                raise FileNotFoundError(f"模型文件不存在：{model_path}")
            predictor = Predictor(str(model_path))
            self._set(model_loaded=True)
        except Exception as e:
            self._set(running=False, error=f"模型加载失败：{e}")
            self.log(f"[错误] 模型加载失败：{e}")
            return

        # --- 手机桥 ---
        try:
            self._bridge = Bridge(port=cfg.bridge.port)
            self._ticker = Ticker(self._bridge, hz=cfg.bridge.hz)
        except Exception as e:
            self._set(running=False, error=f"端口 {cfg.bridge.port} 被占用：{e}")
            self.log(f"[错误] 端口占用：{e}")
            return

        # --- 窗口 ---
        hwnd = win.find_window(cfg.game_exe)
        if not hwnd:
            self._set(running=False, error=f"没找到游戏窗口（{cfg.game_exe}）")
            self.log("[错误] 没找到游戏窗口")
            self._cleanup()
            return
        if win.is_minimized(hwnd):
            win.restore_window(hwnd)
        rect = win.client_rect(hwnd)
        if rect[2] <= 0 or rect[3] <= 0:
            self._set(running=False, error="游戏窗口尺寸异常，请还原窗口后重试")
            self._cleanup()
            return

        problem = win.rect_problem(rect)
        if problem:
            self._set(running=False, error=problem)
            self.log(f"[错误] {problem}")
            self._cleanup()
            return

        try:
            cap = Capture(rect)
        except Exception as e:
            self._set(running=False, error=f"屏幕采集初始化失败：{e}")
            self._cleanup()
            return

        self._set(game_found=True, message="运行中")
        self.log(f"[引擎] 开始：窗口 {rect[2]}x{rect[3]}，采集后端 {cap.backend}")

        dec = KeyDecoder(high=cfg.decoder.high, low=cfg.decoder.low,
                         min_hold=cfg.decoder.min_hold)
        ep = cfg.episode
        interval = 1.0 / max(cfg.fps, 1)
        next_t = time.perf_counter()

        counter = 0
        phase = "idle"
        episode = 0
        lost_since = None
        restart_at = None
        restart_tries = 0
        frames_win = 0
        loops_win = 0
        t_stat = time.perf_counter()
        infer_ms = 0.0
        occluded = False
        last_occ_check = 0.0
        model_ok = True

        try:
            while not self._stop.is_set():
                now = time.perf_counter()
                if now < next_t:
                    time.sleep(max(0.0, next_t - now))
                next_t += interval

                bgr = cap.grab()
                if bgr is None:
                    continue
                loops_win += 1

                # --- 焦点 / 遮挡 ---
                fg = win.is_foreground(hwnd)
                if now - last_occ_check > 0.5:
                    last_occ_check = now
                    occ = win.occlusion_ratio(hwnd, rect) if fg else 1.0
                    if occ > 0.15 and not occluded:
                        occluded = True
                        self.log("[提示] 游戏窗口被其它窗口遮挡，已停止输出")
                    elif occ <= 0.05 and occluded:
                        occluded = False

                # --- 推理 ---
                counter += 1
                if counter % max(cfg.frame_step, 1) == 0:
                    predictor.push(preprocess(bgr))
                    frames_win += 1
                t0 = time.perf_counter()
                probs = predictor.predict() if predictor.ready else np.zeros(7, np.float32)
                infer_ms = (time.perf_counter() - t0) * 1000.0
                states = dec.step(probs)

                # --- 回合状态机 ---
                playing = looks_like_gameplay(bgr)
                if playing:
                    if phase != "playing":
                        episode += 1
                        phase = "playing"
                        self.log(f"[回合] 第 {episode} 局开始")
                    lost_since = None
                    restart_at = None
                else:
                    if phase == "playing":
                        if lost_since is None:
                            lost_since = now
                        elif now - lost_since >= ep.end_seconds:
                            self.log(f"[回合] 第 {episode} 局结束")
                            if ep.auto_restart and self._bridge:
                                restart_tries = 1
                                self._bridge.send_cmd(0x81)
                                restart_at = now
                                phase = "waiting"
                            else:
                                phase = "idle"
                    elif phase == "waiting" and restart_at is not None:
                        gap = now - restart_at
                        if restart_tries < ep.restart_max_tries and gap > ep.restart_retry_gap:
                            restart_tries += 1
                            self._bridge.send_cmd(0x81)
                            restart_at = now
                            self.log(f"[回合] F5 无响应，重试 {restart_tries}")
                        elif restart_tries >= ep.restart_max_tries and gap > ep.restart_retry_gap + 2:
                            if ep.esc_fallback and self._bridge:
                                self._bridge.send_cmd(0x82)
                                self.log("[回合] F5 多次无效，已按 ESC 回大厅")
                            restart_at = None
                            restart_tries = 0
                            phase = "idle"

                # --- 发送 ---
                allow = (fg and not occluded and playing)
                mask = states_to_mask(states) if allow else 0
                if self._ticker:
                    self._ticker.set_active(fg and not occluded)
                    self._ticker.set(mask)

                # --- 状态刷新（每 0.5 秒） ---
                if now - t_stat >= 0.5:
                    t_stat = now
                    fps = loops_win / 0.5      # 控制循环频率（按键网格）
                    loops_win = 0
                    infer_fps = frames_win / 0.5
                    frames_win = 0
                    self._set(foreground=fg, occluded=occluded,
                              phone_connected=self._bridge.connected,
                              episode=episode, phase=phase,
                              fps=round(fps, 1), infer_fps=round(infer_fps, 1),
                              infer_ms=round(infer_ms, 2))
        except Exception as e:
            self.log(f"[错误] 引擎异常：{e}")
            self._set(error=f"引擎异常：{e}")
        finally:
            self._cleanup()
            self._set(running=False, phase="idle",
                      message="已停止", foreground=False)

    # ------------------------------------------------------------------ #
    def _cleanup(self) -> None:
        try:
            if self._ticker:
                self._ticker.close()
        except Exception:
            pass
        try:
            if self._bridge:
                self._bridge.close()
        except Exception:
            pass
        self._ticker = None
        self._bridge = None
