"""概率 -> 按键状态。

模型每帧输出 7 个键的按下概率。直接阈值化会在 0.5 附近抖动，
把一次按键拆成两次或者吞掉，所以用「迟滞 + 最短保持」：
    概率 >= high         -> 按下
    概率 <= low 且已保持 >= min_hold -> 松开
这样一次按键的上升沿稳定对应一次真实的按下。
"""

from __future__ import annotations

import numpy as np

NUM_KEYS = 7
KEY_NAMES = ["d", "f", "j", "k", "S", "L", "Space"]


class KeyDecoder:
    def __init__(self, n: int = NUM_KEYS, high: float = 0.60,
                 low: float = 0.50, min_hold: int = 1):
        self.n = n
        self.high = high
        self.low = low
        self.min_hold = max(1, min_hold)
        self.state = np.zeros(n, dtype=bool)
        self.held = np.zeros(n, dtype=np.int32)

    def reset(self) -> None:
        self.state[:] = False
        self.held[:] = 0

    def step(self, probs: np.ndarray) -> np.ndarray:
        for k in range(self.n):
            p = float(probs[k])
            if not self.state[k]:
                if p >= self.high:
                    self.state[k] = True
                    self.held[k] = 0
            else:
                self.held[k] += 1
                if p <= self.low and self.held[k] >= self.min_hold:
                    self.state[k] = False
                    self.held[k] = 0
        return self.state.copy()


def states_to_mask(states) -> int:
    m = 0
    for i in range(NUM_KEYS):
        if states[i]:
            m |= (1 << i)
    return m & 0x7F
