"""模型推理：把 16 帧历史组成观测窗口，喂给 ONNX。

观测窗口格式（必须与训练严格一致）
--------------------------------
    输入形状 (1, 4, 12, 144, 240) float32

    4 个「时间步」，步间间隔 4 帧（30fps 下约 133ms）
    每步堆叠 4 帧连续画面，每帧 RGB 三通道
    -> 12 通道 = 4 帧 x 3 通道
    -> 整个窗口覆盖 16 帧（约 533ms）历史

    第 k 步的中心帧 = 窗口末尾往回 (steps-1-k)*stride 帧
"""

from __future__ import annotations

from collections import deque

import numpy as np

STEPS = 4
STRIDE = 4
STACK = 4
HIST_LEN = (STEPS - 1) * STRIDE + STACK      # 16
NUM_KEYS = 7


class Predictor:
    def __init__(self, model_path: str, providers: list[str] | None = None):
        import onnxruntime as ort

        avail = ort.get_available_providers()
        if providers is None:
            providers = (["CUDAExecutionProvider"] if "CUDAExecutionProvider" in avail
                         else ["CPUExecutionProvider"])
        self.session = ort.InferenceSession(model_path, providers=providers)
        self.input_name = self.session.get_inputs()[0].name
        shape = self.session.get_inputs()[0].shape
        self.model_path = model_path
        self.input_shape = shape
        self.ring: deque = deque(maxlen=HIST_LEN)

    def reset(self) -> None:
        self.ring.clear()

    def push(self, frame: np.ndarray) -> None:
        """加入一帧预处理后的画面 (3,H,W) uint8。"""
        self.ring.append(frame)

    @property
    def ready(self) -> bool:
        return len(self.ring) == HIST_LEN

    def predict(self) -> np.ndarray:
        """返回 7 个键的按下概率。历史不足时返回全 0。"""
        if not self.ready:
            return np.zeros(NUM_KEYS, dtype=np.float32)
        frames = list(self.ring)
        h, w = frames[0].shape[1], frames[0].shape[2]
        win = np.empty((1, STEPS, STACK * 3, h, w), np.float32)
        for k in range(STEPS):
            center = HIST_LEN - 1 - (STEPS - 1 - k) * STRIDE
            for j in range(STACK):
                src = frames[center - (STACK - 1 - j)]
                win[0, k, j * 3:(j + 1) * 3] = src
        win /= 255.0
        logits = self.session.run(None, {self.input_name: win})[0][0]
        return (1.0 / (1.0 + np.exp(-logits))).astype(np.float32)
