package com.rhythm.hidbridge;

import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.Service;
import android.bluetooth.BluetoothAdapter;
import android.bluetooth.BluetoothDevice;
import android.bluetooth.BluetoothHidDevice;
import android.bluetooth.BluetoothHidDeviceAppSdpSettings;
import android.bluetooth.BluetoothManager;
import android.bluetooth.BluetoothProfile;
import android.content.Intent;
import android.content.pm.ServiceInfo;
import android.os.Build;
import android.os.IBinder;
import android.util.Log;

import java.io.InputStream;
import java.net.InetSocketAddress;
import java.net.Socket;
import java.util.List;
import java.util.Set;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;

/**
 * 手机 → PC 蓝牙 HID 键盘桥（带完整诊断日志）。
 *
 * 数据协议：PC → 手机，每帧 1 字节位掩码
 *   bit0=d  bit1=f  bit2=j  bit3=k  bit4=LShift  bit5=RShift  bit6=Space
 */
public class HidService extends Service {

    private static final String TAG = "RhythmHID";
    private static final String CH = "rhythmhid";
    private static final int NOTIF_ID = 1;

    public static volatile String statusText = "未启动";
    public static volatile String debugLog = "";
    public static volatile int hidState = 0;   // 0=未注册 1=已注册 2=主机已连接
    private int autoRetryLeft = 5;             // 自动重连剩余次数
    public static volatile int tcpState = 0;
    public static volatile int sentReports = 0;
    public static volatile int failedReports = 0;
    /** 按键输出总开关：false 时一律发送全松开 */
    public static volatile boolean outputEnabled = true;

    private static final byte[] KEYBOARD_DESCRIPTOR = {
            0x05, 0x01, 0x09, 0x06, (byte) 0xA1, 0x01,
            0x05, 0x07, 0x19, (byte) 0xE0, 0x29, (byte) 0xE7,
            0x15, 0x00, 0x25, 0x01, 0x75, 0x01, (byte) 0x95, 0x08, (byte) 0x81, 0x02,
            (byte) 0x95, 0x01, 0x75, 0x08, (byte) 0x81, 0x01,
            (byte) 0x95, 0x05, 0x75, 0x01, 0x05, 0x08, 0x19, 0x01, 0x29, 0x05, (byte) 0x91, 0x02,
            (byte) 0x95, 0x01, 0x75, 0x03, (byte) 0x91, 0x01,
            (byte) 0x95, 0x06, 0x75, 0x08, 0x15, 0x00, 0x25, 0x65, 0x05, 0x07,
            0x19, 0x00, 0x29, 0x65, (byte) 0x81, 0x00,
            (byte) 0xC0
    };

    private final ExecutorService pool = Executors.newSingleThreadExecutor();
    private BluetoothAdapter adapter;
    private BluetoothHidDevice hid;
    private BluetoothDevice hostDevice;
    private volatile boolean running = true;
    private volatile int lastMask = -1;
    private String serverAddr = "127.0.0.1:9998";
    private volatile Object serverConn = null;

    private static void dlog(String s) {
        Log.i(TAG, s);
        String t = new java.text.SimpleDateFormat("HH:mm:ss", java.util.Locale.US)
                .format(new java.util.Date());
        debugLog = t + " " + s + "\n" + debugLog;
        if (debugLog.length() > 2000) debugLog = debugLog.substring(0, 2000);
    }

    private final BluetoothHidDevice.Callback cb = new BluetoothHidDevice.Callback() {
        @Override
        public void onAppStatusChanged(BluetoothDevice pluggedDevice, boolean registered) {
            hidState = registered ? 1 : 0;
            dlog("onAppStatusChanged registered=" + registered);
            setStatus(registered ? "HID 已注册，等待 PC 连接" : "HID 注册失败");
        }

        @Override
        public void onConnectionStateChanged(BluetoothDevice device, int state) {
            dlog("连接状态 state=" + state + " dev=" + device);
            if (state == BluetoothProfile.STATE_CONNECTED) {
                hostDevice = device;
                hidState = 2;
                lastMask = -1;
                setStatus("HID 已连接 PC（可发按键）");
                rememberHost(device);
                autoRetryLeft = 5;
            } else {
                hostDevice = null;
                hidState = 1;
                setStatus("HID 已断开，3 秒后尝试重连");
                // 自动重连：蓝牙断开是常见的（省电/距离），不必每次都手动点。
                // 但要有次数上限，否则会一直骚扰附近的音箱/耳机。
                if (hostDevice == null && autoRetryLeft > 0) {
                    autoRetryLeft--;
                    final int left = autoRetryLeft;
                    new Thread(new Runnable() {
                        @Override public void run() {
                            sleep(3000);
                            if (hostDevice == null) {
                                dlog("自动重连（剩余 " + left + " 次）");
                                connectToHost();
                            }
                        }
                    }, "hid-reconnect-auto").start();
                }
            }
        }

        @Override
        public void onSetProtocol(BluetoothDevice device, byte protocol) {
            dlog("onSetProtocol=" + protocol + " (0=BOOT 1=REPORT)");
        }

        @Override
        public void onGetReport(BluetoothDevice device, byte type, byte id, int bufferSize) {
            dlog("onGetReport type=" + type + " id=" + id + " size=" + bufferSize);
            try {
                byte[] data = new byte[bufferSize];
                hid.replyReport(device, type, id, data);
            } catch (Exception e) {
                dlog("replyReport 异常: " + e);
            }
        }

        @Override
        public void onSetReport(BluetoothDevice device, byte type, byte id, byte[] data) {
            dlog("onSetReport type=" + type + " id=" + id + " len=" + (data == null ? -1 : data.length));
        }

        @Override
        public void onInterruptData(BluetoothDevice device, byte reportId, byte[] data) {
            dlog("onInterruptData id=" + reportId + " len=" + (data == null ? -1 : data.length));
        }

        @Override
        public void onVirtualCableUnplug(BluetoothDevice device) {
            dlog("onVirtualCableUnplug");
        }
    };

    @Override
    public IBinder onBind(Intent intent) {
        return null;
    }

    @Override
    public int onStartCommand(Intent intent, int flags, int startId) {
        String host = intent != null ? intent.getStringExtra("host") : null;
        String action = intent != null ? intent.getAction() : null;

        if ("test".equals(action)) {
            // 注意：不能用 pool —— 那条线程被 netLoop() 永久占用，
            // 排在后面的任务永远得不到执行（这正是测试按键没反应的根因）。
            new Thread(new Runnable() {
                @Override public void run() { testKey(); }
            }, "hid-test").start();
            return START_STICKY;
        }

        if ("rehid".equals(action)) {
            dlog("手动重连 HID");
            reconnectHid();
            return START_STICKY;
        }

        if (host != null && !host.isEmpty()) serverAddr = host;
        startAsForeground();

        // 双通道同时开：USB 模式(监听) + WiFi 模式(主动连)。
        // 这样切换网络时不用重启服务，HID 连接不会被打断。
        startOnce();
        return START_STICKY;
    }

    private void testKey() {
        dlog("=== 测试按键 ===");
        if (!outputEnabled) { setStatus("输出已关闭，先打开开关"); return; }
        dlog("hid=" + (hid != null) + " hostDevice=" + (hostDevice != null) + " hidState=" + hidState);
        if (hid != null) {
            try {
                List<BluetoothDevice> conn = hid.getConnectedDevices();
                dlog("getConnectedDevices=" + (conn == null ? "null" : conn.size()));
                if (conn != null) for (BluetoothDevice d : conn) dlog("  └ " + d);
            } catch (Exception e) {
                dlog("getConnectedDevices 异常: " + e);
            }
        }
        if (hostDevice == null) {
            setStatus("测试失败：HID 还没连上 PC");
            return;
        }
        try {
            boolean ok1 = hid.sendReport(hostDevice, 0, buildReport(0x01));
            dlog("sendReport(按下 d) -> " + ok1);
            sleep(120);
            boolean ok2 = hid.sendReport(hostDevice, 0, buildReport(0x00));
            dlog("sendReport(松开)   -> " + ok2);
            if (ok1 && ok2) {
                sentReports++;
                setStatus("测试按键已发送（PC 应收到一个 d）");
            } else {
                failedReports++;
                setStatus("sendReport 返回 false（蓝牙中断通道未就绪）");
            }
        } catch (Exception e) {
            failedReports++;
            dlog("sendReport 异常: " + e);
            setStatus("sendReport 异常：" + e.getClass().getSimpleName());
        }
    }

    private static void sleep(long ms) {
        try { Thread.sleep(ms); } catch (InterruptedException ignored) {}
    }

    private void registerHid() {
        BluetoothManager bm = (BluetoothManager) getSystemService(BLUETOOTH_SERVICE);
        adapter = bm != null ? bm.getAdapter() : null;
        if (adapter == null || !adapter.isEnabled()) {
            dlog("蓝牙未开启");
            setStatus("蓝牙未开启");
            return;
        }
        adapter.getProfileProxy(this, new BluetoothProfile.ServiceListener() {
            @Override
            public void onServiceConnected(int profile, BluetoothProfile proxy) {
                hid = (BluetoothHidDevice) proxy;
                dlog("HID profile proxy 已连接");
                BluetoothHidDeviceAppSdpSettings sdp = new BluetoothHidDeviceAppSdpSettings(
                        "RhythmHID", "Rhythm AI keyboard bridge", "rhythm-ai",
                        (byte) 0x40, KEYBOARD_DESCRIPTOR);
                boolean ok = hid.registerApp(sdp, null, null, getMainExecutor(), cb);
                dlog("registerApp -> " + ok);
                if (ok) {
                    setStatus("HID 已注册，正在连接 PC…");
                    // 注册成功立刻主动发起连接（否则 Windows 永远不会主动连）
                    new Thread(new Runnable() {
                        @Override public void run() {
                            sleep(400);
                            connectToHost();
                        }
                    }, "hid-connect").start();
                } else {
                    // 大概率是上次注册没清干净，等一会儿再试一次
                    setStatus("HID 注册被拒绝，1.2 秒后重试");
                    dlog("注册失败，准备重试");
                    new Thread(new Runnable() {
                        @Override public void run() {
                            sleep(1200);
                            reconnectHid();
                        }
                    }, "hid-retry").start();
                }
            }

            @Override
            public void onServiceDisconnected(int profile) {
                hid = null;
                hidState = 0;
                dlog("HID profile 断开");
            }
        }, BluetoothProfile.HID_DEVICE);
    }

    /** 记住上次连上的 PC，下次直接连它。 */
    private void rememberHost(BluetoothDevice d) {
        try {
            getSharedPreferences("rhythmhid", MODE_PRIVATE)
                    .edit().putString("host_addr", d.getAddress()).apply();
            dlog("已记住 PC: " + d.getAddress());
        } catch (Exception e) {
            dlog("记住 host 失败: " + e);
        }
    }

    private String recallHost() {
        try {
            return getSharedPreferences("rhythmhid", MODE_PRIVATE)
                    .getString("host_addr", null);
        } catch (Exception e) {
            return null;
        }
    }

    /**
     * 主动发起 HID 连接。
     *
     * 这是关键：Windows 不会主动连蓝牙 HID 设备，
     * 必须由手机侧调 hid.connect()，否则只能靠重新配对来逼它建立连接。
     */
    private void connectToHost() {
        if (hid == null || adapter == null) {
            dlog("connectToHost 跳过：hid/adapter 为空");
            return;
        }
        String saved = recallHost();
        Set<BluetoothDevice> bonded;
        try {
            bonded = adapter.getBondedDevices();
        } catch (Exception e) {
            dlog("getBondedDevices 异常: " + e);
            return;
        }
        if (bonded == null || bonded.isEmpty()) {
            dlog("没有已配对的设备");
            return;
        }

        // 优先连上次那台
        if (saved != null) {
            for (BluetoothDevice d : bonded) {
                if (d.getAddress().equalsIgnoreCase(saved)) {
                    tryConnect(d);
                    return;
                }
            }
            dlog("记录的 PC " + saved + " 不在配对列表里，改为逐个尝试");
        }

        // 没有记录：逐台尝试。
        // 注意不能按 getType() 过滤 —— Windows 电脑同时广播 BR/EDR 与 BLE，
        // getType() 常常返回 DEVICE_TYPE_LE，过滤掉就永远连不上电脑。
        // hid.connect() 对不支持 HID host 的设备只会返回 false，无害。
        int tried = 0;
        for (BluetoothDevice d : bonded) {
            if (tried++ >= 8) break;
            tryConnect(d);
        }
    }

    private void tryConnect(BluetoothDevice d) {
        try {
            String name = d.getName();
            int type = d.getType();
            boolean ok = hid.connect(d);
            dlog("hid.connect(" + name + " / " + d.getAddress()
                 + " type=" + type + ") -> " + ok);
        } catch (Exception e) {
            dlog("hid.connect 异常 " + d.getAddress() + ": " + e);
        }
    }

    /**
     * 彻底重连 HID：先注销再注册。
     *
     * 为什么必须这样：registerApp 在已注册状态下会直接返回 false，
     * 所以"重连"必须先 unregisterApp，否则永远注册不上。
     * 注销是异步的，所以要等一小段时间再重新注册。
     */
    private void reconnectHid() {
        dlog("重连 HID：先注销再注册");
        autoRetryLeft = 5;
        setStatus("正在重连 HID…");
        try {
            if (hid != null) {
                try { hid.unregisterApp(); } catch (Exception e) { dlog("unregister 异常: " + e); }
                try {
                    if (adapter != null) {
                        adapter.closeProfileProxy(BluetoothProfile.HID_DEVICE, hid);
                    }
                } catch (Exception ignored) {}
            }
        } catch (Exception ignored) {}
        hid = null;
        hostDevice = null;
        hidState = 0;
        new Thread(new Runnable() {
            @Override public void run() {
                sleep(800);          // 等系统完成注销
                registerHid();
            }
        }, "hid-reconnect").start();
    }

    /**
     * 位掩码 → 8 字节 HID 键盘报告。
     *
     * 关键：游戏里的键位是 D F J K + S(左滑) + L(右滑) + SPC(特殊)，
     * 所以第 5/6 位必须发**字母 S / L**（HID usage 0x16 / 0x0F），
     * 不是 Shift 修饰键——之前发 Shift 导致左右滑永远不触发。
     */
    /** 自动化控制命令（协议里 >=0x80 的字节） */
    private static final int CMD_F5 = 0x81;
    private static final int CMD_ESC = 0x82;
    private static final int CMD_ENTER = 0x83;

    private static int cmdToUsage(int cmd) {
        switch (cmd) {
            case CMD_F5: return 0x3E;
            case CMD_ESC: return 0x29;
            case CMD_ENTER: return 0x28;
            default: return -1;
        }
    }

    /** 单独按一下某个键（按下 + 松开），用于 F5 重开本关 / ESC 返回大厅。 */
    private void tapUsage(int usage, long holdMs) {
        BluetoothHidDevice h = hid;
        BluetoothDevice d = hostDevice;
        if (h == null || d == null || usage < 0) {
            return;
        }
        try {
            byte[] down = new byte[8];
            down[2] = (byte) usage;
            h.sendReport(d, 0, down);
            sleep(holdMs);
            h.sendReport(d, 0, new byte[8]);
            sentReports++;
            dlog("特殊键 usage=0x" + Integer.toHexString(usage));
        } catch (Exception e) {
            dlog("特殊键发送失败: " + e);
        }
    }

    private static byte[] buildReport(int mask) {
        byte[] r = new byte[8];
        r[0] = 0;              // 修饰键（本游戏用不到）
        r[1] = 0;              // 保留
        int i = 2;
        if ((mask & 0x01) != 0) r[i++] = 0x07; // d
        if ((mask & 0x02) != 0) r[i++] = 0x09; // f
        if ((mask & 0x04) != 0) r[i++] = 0x0D; // j
        if ((mask & 0x08) != 0) r[i++] = 0x0E; // k
        if ((mask & 0x10) != 0) r[i++] = 0x16; // s  ← 左滑
        if ((mask & 0x20) != 0) r[i++] = 0x0F; // l  ← 右滑
        if ((mask & 0x40) != 0) r[i++] = 0x2C; // space
        return r;
    }

    private void sendMask(int mask) {
        // >=0x80 是控制命令（F5/ESC/Enter），不走按键状态机
        if (mask >= 0x80) {
            if (outputEnabled) tapUsage(cmdToUsage(mask), 60);
            return;
        }
        // 总开关关闭时，一律发送"全松开"
        if (!outputEnabled) mask = 0;
        lastMask = mask;
        BluetoothHidDevice h = hid;
        BluetoothDevice d = hostDevice;
        if (h == null || d == null) return;
        try {
            boolean ok = h.sendReport(d, 0, buildReport(mask));
            if (ok) sentReports++; else failedReports++;
        } catch (Exception e) {
            failedReports++;
            dlog("sendMask 异常: " + e);
        }
    }

    /** USB 网络共享模式：本机当服务端，PC 主动连过来（PC 是外连方，不受防火墙影响） */
    private void serverLoop() {
        java.net.ServerSocket ss = null;
        try {
            ss = new java.net.ServerSocket();
            ss.setReuseAddress(true);
            ss.bind(new java.net.InetSocketAddress(9999));
            tcpState = 1;
            dlog("USB 模式：监听 9999");
            setStatus("监听 9999（USB 共享网络模式）");
            while (running) {
                Socket c = ss.accept();
                c.setTcpNoDelay(true);
                serverConn = c;
                dlog("PC 已连入 " + c.getRemoteSocketAddress());
                setStatus("PC 已连入（USB）");
                try {
                    InputStream in = c.getInputStream();
                    byte[] buf = new byte[256];
                    int n;
                    while (running && (n = in.read(buf)) > 0) {
                        for (int k = 0; k < n; k++) sendMask(buf[k] & 0xFF);
                    }
                } catch (Exception e) {
                    dlog("读异常: " + e.getMessage());
                } finally {
                    try { c.close(); } catch (Exception ignored) {}
                    serverConn = null;
                    sendMask(0);
                    tcpState = 0;
                }
            }
        } catch (Exception e) {
            dlog("serverLoop 异常: " + e);
            setStatus("监听失败: " + e.getMessage());
        } finally {
            if (ss != null) try { ss.close(); } catch (Exception ignored) {}
        }
    }

    private volatile boolean hidStarted = false;
    private volatile boolean serverStarted = false;
    private volatile boolean clientStarted = false;

    private synchronized void startOnce() {
        if (!hidStarted) {
            hidStarted = true;
            registerHid();
        }
        if (!serverStarted) {
            serverStarted = true;
            new Thread(new Runnable() {
                @Override public void run() { serverLoop(); }
            }, "hid-server").start();
            dlog("已在 9999 监听（USB 模式可用）");
        }
        if (!clientStarted) {
            clientStarted = true;
            new Thread(new Runnable() {
                @Override public void run() { netLoop(); }
            }, "hid-client").start();
            dlog("会主动连接 " + serverAddr + "（WiFi 模式）");
        }
    }

    private void netLoop() {
        while (running) {
            Socket s = null;
            try {
                String[] hp = serverAddr.split(":");
                String host = hp[0];
                int port = hp.length > 1 ? Integer.parseInt(hp[1]) : 9999;
                s = new Socket();
                s.setTcpNoDelay(true);
                s.connect(new InetSocketAddress(host, port), 1500);
                tcpState = 1;
                dlog("TCP 已连接 " + serverAddr);
                setStatus("TCP 已连接 " + serverAddr);
                InputStream in = s.getInputStream();
                byte[] buf = new byte[256];
                int n;
                while (running && (n = in.read(buf)) > 0) {
                    for (int k = 0; k < n; k++) sendMask(buf[k] & 0xFF);
                }
            } catch (Exception e) {
                dlog("TCP: " + e.getMessage());
            } finally {
                if (s != null) try { s.close(); } catch (Exception ignored) {}
                tcpState = serverConn != null ? 1 : 0;
                sendMask(0);
                if (running) setStatus("TCP 断开，2 秒后重试");
            }
            sleep(2000);
        }
    }

    private void startAsForeground() {
        if (Build.VERSION.SDK_INT >= 26) {
            NotificationManager nm = getSystemService(NotificationManager.class);
            if (nm != null) {
                nm.createNotificationChannel(new NotificationChannel(
                        CH, "RhythmHID", NotificationManager.IMPORTANCE_LOW));
            }
        }
        Notification n = buildNotif("正在启动…");
        if (Build.VERSION.SDK_INT >= 29) {
            startForeground(NOTIF_ID, n, ServiceInfo.FOREGROUND_SERVICE_TYPE_CONNECTED_DEVICE);
        } else {
            startForeground(NOTIF_ID, n);
        }
    }

    private Notification buildNotif(String text) {
        Notification.Builder b = Build.VERSION.SDK_INT >= 26
                ? new Notification.Builder(this, CH)
                : new Notification.Builder(this);
        b.setContentTitle("RhythmHID").setContentText(text)
                .setSmallIcon(android.R.drawable.ic_menu_info_details)
                .setOngoing(true);
        return b.build();
    }

    private void setStatus(String text) {
        statusText = text;
        try {
            NotificationManager nm = (NotificationManager) getSystemService(NOTIFICATION_SERVICE);
            if (nm != null) nm.notify(NOTIF_ID, buildNotif(text));
        } catch (Exception ignored) {
        }
    }

    @Override
    public void onDestroy() {
        running = false;
        try { sendMask(0); } catch (Exception ignored) {}
        // 关键：必须先 unregisterApp，否则 Android 侧留下脏注册，
        // 下次启动时 PC 会认为设备状态不一致，被迫删除配对重来。
        if (hid != null) {
            try { hid.unregisterApp(); } catch (Exception e) { dlog("onDestroy unregister 异常: " + e); }
            sleep(300);
        }
        if (hid != null && adapter != null) {
            try { adapter.closeProfileProxy(BluetoothProfile.HID_DEVICE, hid); } catch (Exception ignored) {}
        }
        pool.shutdownNow();
        super.onDestroy();
    }
}

