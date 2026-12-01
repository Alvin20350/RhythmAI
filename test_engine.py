"""引擎诊断工具：不启动图形界面，直接跑一段，把内部状态打印出来。

用途
----
当界面显示不对、或者不确定"游戏窗口有没有检测到 / 手机有没有连上"时，
可以运行这个脚本看详细的内部状态，比看界面更清楚。

用法
----
    cd pc
    python ..\test_engine.py

    # 或者指定配置
    python ..\test_engine.py --config config.json --seconds 15
"""

import argparse
import sys
import time
from pathlib import Path

BASE = Path(__file__).resolve().parent / "pc"
sys.path.insert(0, str(BASE))

from core.config import Config          # noqa: E402
from core.engine import Engine          # noqa: E402


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default=str(BASE / "config.json"))
    ap.add_argument("--seconds", type=int, default=15)
    ap.add_argument("--model", default=None, help="临时换模型")
    args = ap.parse_args()

    cfg = Config.load(args.config)
    if args.model:
        cfg.model = args.model

    logs = []
    eng = Engine(cfg, BASE, log=lambda m: logs.append(m))

    print("启动引擎（不显示界面）…")
    print(f"模型: {cfg.model}")
    print(f"游戏进程: {cfg.game_exe}")
    print()

    eng.start()
    try:
        for i in range(args.seconds):
            time.sleep(1)
            st = eng.status()
            print(f"  [{i+1:>2}s] 运行={st.running} 游戏={st.game_found} "
                  f"前台={st.foreground} 遮挡={st.occluded} "
                  f"手机={st.phone_connected} 阶段={st.phase} "
                  f"fps={st.fps} 推理={st.infer_ms}ms"
                  + (f"  ⚠ {st.error}" if st.error else ""))
            if st.error:
                break
    except KeyboardInterrupt:
        print("\n收到中断")
    finally:
        eng.stop()

    print("\n--- 引擎日志 ---")
    for m in logs:
        print(" ", m)
    print("\n提示：")
    print("  · 游戏=False  -> 游戏没开，或进程名不对（改 config.json 的 game_exe）")
    print("  · 前台=False  -> 游戏窗口不在最前面，按键会被停发")
    print("  · 遮挡=True   -> 游戏窗口被别的窗口盖住了，请移开")
    print("  · 手机=False  -> 手机 App 没连上，检查数据线与 App 状态")


if __name__ == "__main__":
    main()
