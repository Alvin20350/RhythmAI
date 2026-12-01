"""PC 侧 TCP 服务端：手机 App 连上来后，把按键位掩码推给它。

协议（PC -> 手机，每字节一个命令）
--------------------------------
    0x00 ~ 0x7F   7 键位掩码
                  bit0=d bit1=f bit2=j bit3=k bit4=S(左滑) bit5=L(右滑) bit6=Space
    0x81          按一下 F5（重开本关）
    0x82          按一下 ESC（返回大厅）

为什么要 150Hz 心跳
-------------------
蓝牙 HID 的状态型设备，重复发送同一报告不会产生额外按键事件。
实测（adb 隧道 + 蓝牙）：
    30Hz   中位 35.9ms  抖动 14.6
    60Hz   中位 22.6ms  抖动 21.8
    150Hz  中位 13~17ms 抖动 3.7~15   <- 甜点
    200Hz  中位 13.2ms  抖动 20.8     <- 开始排队
高频重复能把链路"焐热"，把按键延迟压到接近物理下限。
"""

from __future__ import annotations

import socket
import threading
import time


class Bridge:
    def __init__(self, port: int = 9999, bind: str = "0.0.0.0"):
        self.conn: socket.socket | None = None
        self.last: int = -1
        self._lock = threading.Lock()
        self.port = port
        self.srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.srv.bind((bind, port))
        self.srv.listen(1)
        threading.Thread(target=self._accept_loop, daemon=True).start()

    def _accept_loop(self) -> None:
        while True:
            try:
                conn, addr = self.srv.accept()
            except OSError:
                return
            with self._lock:
                self.conn = conn
                self.last = -1
            print(f"[bridge] 手机已连接 {addr[0]}:{addr[1]}")
            try:
                conn.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            except OSError:
                pass

    @property
    def connected(self) -> bool:
        return self.conn is not None

    def send_mask(self, mask: int, force: bool = False) -> None:
        if mask == self.last and not force:
            return
        self.last = mask
        with self._lock:
            if self.conn is None:
                return
            try:
                self.conn.sendall(bytes([mask & 0xFF]))
            except OSError:
                self.conn = None
                self.last = -1

    def send_cmd(self, code: int) -> None:
        """0x81=F5, 0x82=ESC。"""
        with self._lock:
            if self.conn is None:
                return
            try:
                self.conn.sendall(bytes([code & 0xFF]))
            except OSError:
                self.conn = None

    def close(self) -> None:
        with self._lock:
            if self.conn is not None:
                try:
                    self.conn.close()
                except OSError:
                    pass
                self.conn = None
        try:
            self.srv.close()
        except OSError:
            pass


class Ticker:
    """以固定高频重复发送当前掩码（把蓝牙链路焐热）。"""

    def __init__(self, bridge: Bridge, hz: float = 150.0):
        self.bridge = bridge
        self.hz = hz
        self.mask = 0
        self.stop = False
        self.active = True
        threading.Thread(target=self._run, daemon=True).start()

    def set(self, mask: int) -> None:
        self.mask = mask & 0x7F

    def set_active(self, on: bool) -> None:
        """游戏切到后台时彻底停发，避免无意义地一直发。"""
        if on != self.active:
            self.active = on
            if not on:
                try:
                    self.bridge.send_mask(0, force=True)
                except Exception:
                    pass

    def _run(self) -> None:
        period = 1.0 / max(self.hz, 1.0)
        while not self.stop:
            if self.active:
                self.bridge.send_mask(self.mask, force=True)
                time.sleep(period)
            else:
                time.sleep(0.05)

    def close(self) -> None:
        self.stop = True
        self.mask = 0
        try:
            self.bridge.send_mask(0, force=True)
        except Exception:
            pass
