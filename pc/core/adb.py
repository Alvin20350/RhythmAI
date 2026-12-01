"""adb 辅助：自动建立 USB 隧道，用户不需要手敲任何命令。

用户在手机上只需要做一次：
    设置 -> 关于手机 -> 连点「版本号」7 次 -> 开发者选项 -> 打开「USB 调试」
之后每次只要插上数据线。

本模块负责：
    1. 找到 adb（优先用程序目录下的 adb.exe，其次找系统 PATH）
    2. 检查是否已连接设备
    3. 建立端口反向映射（手机 127.0.0.1:9998 -> PC 9999）
    4. 拉起手机端 App
"""

from __future__ import annotations

import shutil
import subprocess
import sys
import time
from pathlib import Path

REMOTE_PORT = 9998       # 手机 App 可能填 9998
EXTRA_REMOTE_PORT = 9999 # 也可能填 9999（两个都映射）
LOCAL_PORT = 9999
APP_PACKAGE = "com.rhythm.hidbridge"
APP_ACTIVITY = f"{APP_PACKAGE}/.MainActivity"


def find_adb() -> str | None:
    """按优先级查找 adb.exe。"""
    candidates = []
    # 1) 打包后放在程序目录的 bin/ 下
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parents[1]))
    candidates.append(base / "bin" / "adb.exe")
    candidates.append(Path(sys.executable).parent / "bin" / "adb.exe")
    # 2) 常见 SDK 路径
    candidates.append(Path(r"C:\Android\sdk\platform-tools\adb.exe"))
    candidates.append(Path.home() / "AppData/Local/Android/Sdk/platform-tools/adb.exe")
    for c in candidates:
        if c.exists():
            return str(c)
    # 3) PATH
    return shutil.which("adb")


def _run(adb: str, *args: str, timeout: float = 10.0,
         port: int | None = None) -> tuple[int, str]:
    cmd = [adb]
    if port is not None:
        cmd += ["-P", str(port)]
    cmd += list(args)
    try:
        p = subprocess.run(cmd, capture_output=True, text=True,
                           timeout=timeout,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        return p.returncode, (p.stdout or "") + (p.stderr or "")
    except subprocess.TimeoutExpired:
        return -1, "timeout"
    except Exception as e:
        return -2, str(e)


def _try_ports(adb: str, args: tuple[str, ...], timeout: float = 10.0):
    """在候选端口里找一个能用的，返回 (port, code, out)。"""
    last = None
    for port in AdbHelper.PORT_CANDIDATES:
        code, out = _run(adb, *args, timeout=timeout, port=port)
        if code == 0 and "cannot connect" not in out and "failed to start daemon" not in out:
            return port, code, out
        last = (port, code, out)
    return last if last else (None, -1, "no port available")


class AdbHelper:
    # 5037 是 adb 默认端口，其余是备选（避开 Windows 保留区间）
    PORT_CANDIDATES = [5037, 6001, 6100, 5500, 7001]

    def __init__(self, adb_path: str | None = None, remote_port: int = REMOTE_PORT,
                 local_port: int = LOCAL_PORT):
        self.adb = adb_path or find_adb()
        self.remote_port = remote_port
        self.local_port = local_port
        self.last_error = ""
        self.server_port: int | None = None      # 实际可用的 adb server 端口

    @property
    def available(self) -> bool:
        return bool(self.adb and Path(self.adb).exists() or
                    (self.adb and shutil.which(self.adb)))

    def devices(self) -> list[str]:
        if not self.available:
            self.last_error = "找不到 adb.exe"
            return []

        def parse(out: str) -> list[str]:
            out = out.replace("\r", "")
            return [ln.split("\t")[0] for ln in out.splitlines()[1:]
                    if "\tdevice" in ln]

        # 已知端口且能看到设备，直接用
        if self.server_port:
            code, out = _run(self.adb, "devices", port=self.server_port)
            devs = parse(out) if code == 0 else []
            if devs:
                return devs

        # 逐个尝试，优先返回「真的有设备」的端口
        reachable = None
        for port in self.PORT_CANDIDATES:
            code, out = _run(self.adb, "devices", port=port)
            low = out.lower()
            if code != 0 or "cannot connect" in low or "failed to start" in low:
                continue
            devs = parse(out)
            if devs:
                self.server_port = port
                return devs
            if reachable is None:
                reachable = port      # daemon 能起但没设备，先记着

        if reachable is not None:
            self.server_port = reachable
            self.last_error = ("adb 能看到 daemon 但没检测到手机。请确认：\n"
                               "  1. 手机已开启「USB 调试」\n"
                               "  2. 数据线已连接（不是只能充电的线）\n"
                               "  3. 手机上弹出的「允许调试」点确定\n"
                               "提示：如果插着多台安卓设备或另一个 adb 客户端正在占用，"
                               "本程序可能看不到手机。")
        else:
            self.last_error = ("adb 无法启动（5037 等端口可能被系统保留）。\n"
                               "装了 WSL2 / Docker / Hyper-V 时很常见，\n"
                               "可改用 WiFi 连接方式。")
        return []

    def ensure_tunnel(self) -> tuple[bool, str]:
        """建立反向隧道并拉起 App。返回 (成功, 说明)。"""
        devs = self.devices()
        if not devs:
            self.last_error = ("未检测到手机。请确认：\n"
                               "  1. 手机已开启「USB 调试」\n"
                               "  2. 数据线已连接（不是只能充电的线）\n"
                               "  3. 手机上弹出的「允许调试」点确定")
            return False, self.last_error

        # 手机 App 的地址可能是 9998 也可能是 9999，两个都映射上
        ok_any = False
        details = []
        for remote in (self.remote_port, EXTRA_REMOTE_PORT):
            _run(self.adb, "reverse", "--remove", f"tcp:{remote}",
                 timeout=5, port=self.server_port)
            code, out = _run(self.adb, "reverse", f"tcp:{remote}",
                             f"tcp:{self.local_port}", port=self.server_port)
            low = out.lower()
            if "address already in use" in low:
                ok_any = True
                details.append(f"tcp:{remote} 已存在")
            elif code != 0 or "error" in low:
                details.append(f"tcp:{remote} 失败（{out.strip()[:40]}）")
            else:
                ok_any = True
                details.append(f"tcp:{remote} OK")
        if not ok_any:
            self.last_error = "建立隧道失败：" + "；".join(details)
            return False, self.last_error

        # 拉起手机端 App（失败不致命，用户可能已经手动打开了）
        _run(self.adb, "shell", "am", "start", "-n", APP_ACTIVITY,
             port=self.server_port)
        return True, "隧道已建立（" + "；".join(details) + "）"

    def clear_tunnel(self) -> None:
        if self.available:
            _run(self.adb, "reverse", "--remove",
                 f"tcp:{self.remote_port}", timeout=5, port=self.server_port)

    def diagnose(self) -> str:
        if not self.available:
            return "找不到 adb.exe，请使用 WiFi 连接方式"
        devs = self.devices()
        if not devs:
            return "adb 未检测到设备"
        return f"已连接设备：{', '.join(devs)}"
