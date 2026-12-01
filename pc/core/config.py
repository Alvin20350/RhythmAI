"""配置：默认值 + 读写 JSON。用户可以在界面里改，也可以直接编辑文件。"""

from __future__ import annotations

import json
from dataclasses import dataclass, field, asdict
from pathlib import Path


@dataclass
class DecoderCfg:
    high: float = 0.60          # 按下阈值
    low: float = 0.50           # 松开阈值（要低于 high）
    min_hold: int = 1           # 最短保持帧数


@dataclass
class BridgeCfg:
    port: int = 9999            # PC 监听端口
    hz: float = 150.0           # 心跳频率（150 是实测最优点）


@dataclass
class EpisodeCfg:
    auto_restart: bool = True   # 打完自动按 F5 重开本关
    end_seconds: float = 2.5    # 判定线消失多久算一局结束
    restart_max_tries: int = 3  # F5 最多重试几次
    restart_retry_gap: float = 6.0
    esc_fallback: bool = True   # F5 多次失败后按 ESC 回大厅


@dataclass
class Config:
    game_exe: str = "nikke.exe"
    model: str = "assets/ab_hard_ref.onnx"
    fps: int = 60
    frame_step: int = 2         # 每 N 帧取一帧做推理（60fps 下 2 -> 30fps）
    connection: str = "usb"     # usb / wifi
    wifi_host: str = ""         # WiFi 模式下手机要连的 PC 地址
    decoder: DecoderCfg = field(default_factory=DecoderCfg)
    bridge: BridgeCfg = field(default_factory=BridgeCfg)
    episode: EpisodeCfg = field(default_factory=EpisodeCfg)
    minimize_to_tray: bool = True

    # ---------------- 读写 ----------------
    @classmethod
    def load(cls, path: str | Path) -> "Config":
        p = Path(path)
        if not p.exists():
            cfg = cls()
            cfg.save(p)
            return cfg
        raw = json.loads(p.read_text(encoding="utf-8"))
        cfg = cls()
        for k, v in raw.items():
            if not hasattr(cfg, k):
                continue
            cur = getattr(cfg, k)
            if isinstance(cur, (DecoderCfg, BridgeCfg, EpisodeCfg)) and isinstance(v, dict):
                for kk, vv in v.items():
                    if hasattr(cur, kk):
                        setattr(cur, kk, vv)
            else:
                setattr(cfg, k, v)
        return cfg

    def save(self, path: str | Path) -> None:
        Path(path).write_text(
            json.dumps(asdict(self), ensure_ascii=False, indent=2), encoding="utf-8")

    def resolve_model(self, base_dir: str | Path) -> Path:
        m = Path(self.model)
        return m if m.is_absolute() else Path(base_dir) / m

