package com.rhythm.hidbridge;

import android.Manifest;
import android.app.Activity;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.graphics.Color;
import android.graphics.Typeface;
import android.graphics.drawable.GradientDrawable;
import android.os.Build;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.text.InputType;
import android.view.Gravity;
import android.view.View;
import android.view.ViewGroup;
import android.widget.Button;
import android.widget.EditText;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.TextView;

/**
 * RhythmHID 界面
 *
 * 设计原则
 * --------
 * 1. 用户只需要看两件事：蓝牙键盘通了吗、电脑连上了吗
 * 2. 打开就自动启动，不用点按钮
 * 3. 地址、日志、统计等工程信息全部折叠到「高级设置」
 * 4. 出问题时给出人能看懂的下一步操作，而不是状态码
 */
public class MainActivity extends Activity {

    private static final int BG        = 0xFF0F1115;
    private static final int CARD      = 0xFF1A1D22;
    private static final int CARD_DIM  = 0xFF161A1F;
    private static final int TXT       = 0xFFEDEFF2;
    private static final int TXT_DIM   = 0xFF8B92A0;
    private static final int GREEN     = 0xFF34C759;
    private static final int YELLOW    = 0xFFFFB020;
    private static final int RED       = 0xFFFF453A;
    private static final int BLUE      = 0xFF4C8DFF;

    private TextView hidDot, hidTitle, hidSub;
    private TextView tcpDot, tcpTitle, tcpSub;
    private TextView tipView, statsView, logView;
    private LinearLayout advancedBox;
    private EditText hostEdit;
    private Button advancedToggle;
    private boolean advancedOpen = false;
    private boolean started = false;

    private final Handler ui = new Handler(Looper.getMainLooper());

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        // 去掉系统标题栏，避免顶部出现重复的 "RhythmHID"
        try {
            requestWindowFeature(android.view.Window.FEATURE_NO_TITLE);
        } catch (Exception ignored) {}

        LinearLayout root = new LinearLayout(this);
        root.setOrientation(LinearLayout.VERTICAL);
        root.setBackgroundColor(BG);
        root.setPadding(dp(20), dp(28), dp(20), dp(24));

        // ---------- 标题 ----------
        TextView title = new TextView(this);
        title.setText("RhythmHID");
        title.setTextSize(26);
        title.setTypeface(Typeface.DEFAULT_BOLD);
        title.setTextColor(TXT);
        root.addView(title);

        TextView sub = new TextView(this);
        sub.setText("把手机变成一个蓝牙键盘");
        sub.setTextSize(13);
        sub.setTextColor(TXT_DIM);
        sub.setPadding(0, dp(4), 0, dp(20));
        root.addView(sub);

        // ---------- 两张状态卡 ----------
        LinearLayout hidCard = card(root);
        hidDot = dot(hidCard);
        LinearLayout hidCol = col(hidCard);
        hidTitle = cardTitle(hidCol, "蓝牙键盘");
        hidSub = cardSub(hidCol);

        LinearLayout tcpCard = card(root);
        tcpDot = dot(tcpCard);
        LinearLayout tcpCol = col(tcpCard);
        tcpTitle = cardTitle(tcpCol, "电脑连接");
        tcpSub = cardSub(tcpCol);

        // ---------- 主按钮 ----------
        Button start = new Button(this);
        start.setText("启动键盘桥");
        start.setTextSize(16);
        start.setAllCaps(false);
        start.setTextColor(0xFFFFFFFF);
        start.setBackground(roundRect(BLUE, dp(14)));
        LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, dp(52));
        lp.topMargin = dp(22);
        start.setOnClickListener(new View.OnClickListener() {
            @Override public void onClick(View v) { startBridge(); }
        });
        root.addView(start, lp);

        // ---------- 次级按钮 ----------
        LinearLayout row = new LinearLayout(this);
        row.setOrientation(LinearLayout.HORIZONTAL);
        LinearLayout.LayoutParams rlp = new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT);
        rlp.topMargin = dp(10);
        root.addView(row, rlp);

        Button rehid = ghostButton("重连蓝牙");
        rehid.setOnClickListener(new View.OnClickListener() {
            @Override public void onClick(View v) { reconnectHid(); }
        });
        row.addView(rehid, new LinearLayout.LayoutParams(0,
                ViewGroup.LayoutParams.WRAP_CONTENT, 1f));

        Button test = ghostButton("测试按键");
        test.setOnClickListener(new View.OnClickListener() {
            @Override public void onClick(View v) { testKey(); }
        });
        LinearLayout.LayoutParams testLp = new LinearLayout.LayoutParams(0,
                ViewGroup.LayoutParams.WRAP_CONTENT, 1f);
        testLp.leftMargin = dp(10);
        row.addView(test, testLp);

        // ---------- 提示 ----------
        tipView = new TextView(this);
        tipView.setTextSize(13);
        tipView.setTextColor(TXT_DIM);
        tipView.setLineSpacing(dp(3), 1f);
        LinearLayout.LayoutParams tlp = new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT);
        tlp.topMargin = dp(18);
        root.addView(tipView, tlp);

        // ---------- 高级设置（折叠） ----------
        advancedToggle = new Button(this);
        advancedToggle.setText("▸  高级设置");
        advancedToggle.setTextSize(13);
        advancedToggle.setAllCaps(false);
        advancedToggle.setTextColor(TXT_DIM);
        advancedToggle.setBackgroundColor(Color.TRANSPARENT);
        advancedToggle.setGravity(Gravity.START | Gravity.CENTER_VERTICAL);
        advancedToggle.setPadding(0, dp(8), 0, dp(8));
        LinearLayout.LayoutParams alp = new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT);
        alp.topMargin = dp(18);
        advancedToggle.setOnClickListener(new View.OnClickListener() {
            @Override public void onClick(View v) { toggleAdvanced(); }
        });
        root.addView(advancedToggle, alp);

        advancedBox = new LinearLayout(this);
        advancedBox.setOrientation(LinearLayout.VERTICAL);
        advancedBox.setBackground(roundRect(CARD_DIM, dp(12)));
        advancedBox.setPadding(dp(14), dp(14), dp(14), dp(14));
        advancedBox.setVisibility(View.GONE);

        TextView hostLabel = new TextView(this);
        hostLabel.setText("电脑地址");
        hostLabel.setTextSize(12);
        hostLabel.setTextColor(TXT_DIM);
        advancedBox.addView(hostLabel);

        hostEdit = new EditText(this);
        hostEdit.setText(prefs().getString("host", "127.0.0.1:9998"));
        hostEdit.setInputType(InputType.TYPE_CLASS_TEXT);
        hostEdit.setTextSize(14);
        hostEdit.setTextColor(TXT);
        advancedBox.addView(hostEdit);

        TextView hostHint = new TextView(this);
        hostHint.setText("USB 连接时保持 127.0.0.1:9998 即可，一般不需要改。");
        hostHint.setTextSize(11);
        hostHint.setTextColor(TXT_DIM);
        hostHint.setPadding(0, 0, 0, dp(10));
        advancedBox.addView(hostHint);

        statsView = new TextView(this);
        statsView.setTextSize(11);
        statsView.setTextColor(TXT_DIM);
        statsView.setPadding(0, 0, 0, dp(6));
        advancedBox.addView(statsView);

        logView = new TextView(this);
        logView.setTextSize(10);
        logView.setTextColor(0xFF6B7280);
        logView.setTypeface(Typeface.MONOSPACE);
        logView.setMaxLines(14);
        advancedBox.addView(logView);

        Button stop = new Button(this);
        stop.setText("停止服务");
        stop.setTextSize(13);
        stop.setAllCaps(false);
        stop.setTextColor(RED);
        stop.setBackgroundColor(Color.TRANSPARENT);
        stop.setPadding(0, dp(6), 0, 0);
        stop.setOnClickListener(new View.OnClickListener() {
            @Override public void onClick(View v) {
                stopService(new Intent(MainActivity.this, HidService.class));
                HidService.statusText = "已停止";
                started = false;
            }
        });
        advancedBox.addView(stop);

        LinearLayout.LayoutParams blp = new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT);
        blp.topMargin = dp(8);
        root.addView(advancedBox, blp);

        ScrollView sv = new ScrollView(this);
        sv.setBackgroundColor(BG);
        sv.addView(root);
        setContentView(sv);

        requestPerms();
        ui.post(poll);

        // 打开即自动启动
        ui.postDelayed(new Runnable() {
            @Override public void run() {
                if (!started) startBridge();
            }
        }, 700);
    }

    // ------------------------------------------------------------------ //
    // 小工具
    // ------------------------------------------------------------------ //
    private int dp(int v) {
        return Math.round(v * getResources().getDisplayMetrics().density);
    }

    private GradientDrawable roundRect(int color, int radius) {
        GradientDrawable g = new GradientDrawable();
        g.setColor(color);
        g.setCornerRadius(radius);
        return g;
    }

    private LinearLayout card(LinearLayout parent) {
        LinearLayout c = new LinearLayout(this);
        c.setOrientation(LinearLayout.HORIZONTAL);
        c.setBackground(roundRect(CARD, dp(14)));
        c.setPadding(dp(16), dp(16), dp(16), dp(16));
        c.setGravity(Gravity.CENTER_VERTICAL);
        LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT);
        lp.bottomMargin = dp(10);
        parent.addView(c, lp);
        return c;
    }

    private TextView dot(LinearLayout parent) {
        TextView d = new TextView(this);
        d.setText("●");
        d.setTextSize(20);
        d.setTextColor(TXT_DIM);
        LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.WRAP_CONTENT, ViewGroup.LayoutParams.WRAP_CONTENT);
        lp.rightMargin = dp(14);
        parent.addView(d, lp);
        return d;
    }

    private LinearLayout col(LinearLayout parent) {
        LinearLayout c = new LinearLayout(this);
        c.setOrientation(LinearLayout.VERTICAL);
        parent.addView(c, new LinearLayout.LayoutParams(0,
                ViewGroup.LayoutParams.WRAP_CONTENT, 1f));
        return c;
    }

    private TextView cardTitle(LinearLayout parent, String s) {
        TextView t = new TextView(this);
        t.setText(s);
        t.setTextSize(16);
        t.setTypeface(Typeface.DEFAULT_BOLD);
        t.setTextColor(TXT);
        parent.addView(t);
        return t;
    }

    private TextView cardSub(LinearLayout parent) {
        TextView t = new TextView(this);
        t.setTextSize(12);
        t.setTextColor(TXT_DIM);
        t.setPadding(0, dp(3), 0, 0);
        parent.addView(t);
        return t;
    }

    private Button ghostButton(String s) {
        Button b = new Button(this);
        b.setText(s);
        b.setTextSize(14);
        b.setAllCaps(false);
        b.setTextColor(TXT);
        b.setBackground(roundRect(CARD, dp(12)));
        return b;
    }

    private android.content.SharedPreferences prefs() {
        return getSharedPreferences("rhythmhid", MODE_PRIVATE);
    }

    private void toggleAdvanced() {
        advancedOpen = !advancedOpen;
        advancedBox.setVisibility(advancedOpen ? View.VISIBLE : View.GONE);
        advancedToggle.setText(advancedOpen ? "▾  高级设置" : "▸  高级设置");
    }

    // ------------------------------------------------------------------ //
    // 状态轮询
    // ------------------------------------------------------------------ //
    private final Runnable poll = new Runnable() {
        @Override public void run() {
            int hs = HidService.hidState;

            if (hs == 2) {
                hidDot.setTextColor(GREEN);
                hidTitle.setText("已连接电脑");
                hidSub.setText("按键可以直接发送");
                hidTitle.setTextColor(TXT);
            } else if (hs == 1) {
                hidDot.setTextColor(YELLOW);
                hidTitle.setText("已注册，等待电脑");
                hidSub.setText("如果一直停在这里，点「重连蓝牙」；还不行就重新配对");
                hidTitle.setTextColor(TXT);
            } else {
                hidDot.setTextColor(RED);
                hidTitle.setText("未连接");
                hidSub.setText("请先在手机的蓝牙设置里与电脑配对");
                hidTitle.setTextColor(TXT);
            }

            if (HidService.tcpState == 1) {
                tcpDot.setTextColor(GREEN);
                tcpTitle.setText("已连接电脑");
                tcpSub.setText("键盘桥已就绪");
            } else {
                tcpDot.setTextColor(RED);
                tcpTitle.setText("未连接");
                tcpSub.setText(started ? "请确认数据线已连接、电脑端已启动"
                                       : "点上面的按钮启动");
            }

            boolean allOk = (hs == 2) && (HidService.tcpState == 1);
            if (allOk) {
                tipView.setText("✓ 一切就绪，可以回到电脑开始打歌了");
                tipView.setTextColor(GREEN);
            } else if (!started) {
                tipView.setText("点「启动键盘桥」开始。");
                tipView.setTextColor(TXT_DIM);
            } else {
                tipView.setText("两项都变成绿色后才能使用。\n"
                        + "· 蓝牙键盘红：手机蓝牙未与电脑配对\n"
                        + "· 电脑连接红：数据线没插好，或电脑端程序没启动");
                tipView.setTextColor(YELLOW);
            }

            statsView.setText("已发送 " + HidService.sentReports
                    + "  失败 " + HidService.failedReports);
            logView.setText(HidService.statusText + "\n\n" + HidService.debugLog);

            ui.postDelayed(this, 400);
        }
    };

    // ------------------------------------------------------------------ //
    private void requestPerms() {
        java.util.ArrayList<String> need = new java.util.ArrayList<String>();
        if (Build.VERSION.SDK_INT >= 31
                && checkSelfPermission(Manifest.permission.BLUETOOTH_CONNECT)
                   != PackageManager.PERMISSION_GRANTED) {
            need.add(Manifest.permission.BLUETOOTH_CONNECT);
        }
        if (Build.VERSION.SDK_INT >= 33
                && checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS)
                   != PackageManager.PERMISSION_GRANTED) {
            need.add(Manifest.permission.POST_NOTIFICATIONS);
        }
        if (!need.isEmpty()) {
            requestPermissions(need.toArray(new String[need.size()]), 100);
        }
    }

    private void startBridge() {
        String host = hostEdit.getText().toString().trim();
        if (host.isEmpty()) host = "127.0.0.1:9998";
        prefs().edit().putString("host", host).apply();
        Intent i = new Intent(this, HidService.class);
        i.putExtra("host", host);
        if (Build.VERSION.SDK_INT >= 26) startForegroundService(i); else startService(i);
        started = true;
    }

    private void reconnectHid() {
        Intent i = new Intent(this, HidService.class);
        i.setAction("rehid");
        if (Build.VERSION.SDK_INT >= 26) startForegroundService(i); else startService(i);
        started = true;
    }

    private void testKey() {
        Intent i = new Intent(this, HidService.class);
        i.setAction("test");
        if (Build.VERSION.SDK_INT >= 26) startForegroundService(i); else startService(i);
    }
}
