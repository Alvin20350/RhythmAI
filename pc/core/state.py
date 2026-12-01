"""打歌界面检测：画面中下部是否有一条横贯的橙色判定线。

为什么不用"最长连续段"：判定线上常有音符遮挡（白色滑块会把线切成几段）。
改用「跨度 + 密度」：
    跨度 = 该行橙色像素的最左到最右
    密度 = 橙色像素数 / 跨度
被音符挖掉几个缺口也能识别。
"""

from __future__ import annotations

import numpy as np
import cv2


def looks_like_gameplay(bgr: np.ndarray, min_span: float = 0.55) -> bool:
    if bgr is None:
        return False
    h, w = bgr.shape[:2]
    y1, y2 = int(h * 0.60), int(h * 0.85)
    x1, x2 = int(w * 0.15), int(w * 0.85)
    band = bgr[y1:y2, x1:x2]
    if band.size == 0:
        return False
    hsv = cv2.cvtColor(band, cv2.COLOR_BGR2HSV)
    mask = cv2.inRange(hsv, (5, 80, 120), (35, 255, 255))

    bw = x2 - x1
    need_span = int(bw * min_span)
    counts = (mask > 0).sum(axis=1)
    for ri in np.flatnonzero(counts >= need_span * 0.5):
        xs = np.flatnonzero(mask[ri] > 0)
        if xs.size < 2:
            continue
        span = int(xs[-1] - xs[0])
        if span < need_span:
            continue
        if xs.size / float(span + 1) >= 0.5:
            return True
    return False
