"""画面采集与预处理。

预处理必须与训练时**逐像素一致**：
    裁剪 -> 缩放 -> BGR 转 RGB -> 转 CHW
任何一步不同，模型输出都会偏掉。
"""

from __future__ import annotations

import numpy as np

try:
    import cv2
except ImportError:  # pragma: no cover
    cv2 = None

# 游戏窗口的裁剪区域（相对窗口宽高的比例）
CROP_PC = (0.335, 0.237, 0.665, 0.915)

# 模型输入尺寸
OUT_W, OUT_H = 240, 144


def preprocess(bgr: np.ndarray, out_w: int = OUT_W, out_h: int = OUT_H) -> np.ndarray:
    """BGR 全窗口帧 -> (3, H, W) RGB uint8。"""
    h, w = bgr.shape[:2]
    x1, y1, x2, y2 = CROP_PC
    img = bgr[int(y1 * h):int(y2 * h), int(x1 * w):int(x2 * w)]
    img = cv2.resize(img, (out_w, out_h), interpolation=cv2.INTER_AREA)
    img = cv2.cvtColor(img, cv2.COLOR_BGR2RGB)
    return img.transpose(2, 0, 1)


class Capture:
    """屏幕采集。优先 dxcam（DirectX 桌面复制，约 1.4ms），失败回退 mss。"""

    def __init__(self, rect: tuple[int, int, int, int]):
        self.rect = rect
        self._cam = None
        self._sct = None
        self._last = None
        self._backend = ""
        self._init_backend()

    def _init_backend(self) -> None:
        try:
            import dxcam
            self._cam = dxcam.create(output_idx=0, output_color="BGR")
            x, y, w, h = self.rect
            self._region = (x, y, x + w, y + h)
            self._backend = "dxcam"
            return
        except Exception:
            self._cam = None
        try:
            import mss
            self._sct = mss.mss()
            self._backend = "mss"
        except Exception as e:
            raise RuntimeError(f"无法初始化屏幕采集：{e}")

    @property
    def backend(self) -> str:
        return self._backend

    def update_rect(self, rect: tuple[int, int, int, int]) -> None:
        self.rect = rect
        x, y, w, h = rect
        self._region = (x, y, x + w, y + h)

    def grab(self) -> np.ndarray | None:
        """抓一帧。失败时返回上一帧（避免主循环中断）。"""
        if self._backend == "dxcam":
            f = self._cam.grab(region=self._region)
            if f is not None:
                self._last = f
            return self._last
        mon = {"left": self.rect[0], "top": self.rect[1],
               "width": self.rect[2], "height": self.rect[3]}
        shot = np.asarray(self._sct.grab(mon))
        return cv2.cvtColor(shot, cv2.COLOR_BGRA2BGR)
