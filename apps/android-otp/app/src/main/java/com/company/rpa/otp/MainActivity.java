package com.company.rpa.otp;

import android.Manifest;
import android.app.Activity;
import android.content.Context;
import android.content.SharedPreferences;
import android.graphics.Color;
import android.graphics.Typeface;
import android.graphics.drawable.GradientDrawable;
import android.os.Bundle;
import android.text.InputType;
import android.view.Gravity;
import android.view.View;
import android.view.ViewGroup;
import android.widget.Button;
import android.widget.ArrayAdapter;
import android.widget.AdapterView;
import android.widget.EditText;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.Space;
import android.widget.Spinner;
import android.widget.Switch;
import android.widget.TextView;
import org.json.JSONArray;
import org.json.JSONObject;

import java.util.ArrayList;
import java.util.List;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;

public class MainActivity extends Activity {
    private static final int SMS_PERMISSION = 100;
    private static final String PREFS = "otp_settings";
    private static final int INK = Color.rgb(55, 64, 75);
    private static final int MUTED = Color.rgb(112, 123, 137);
    private static final int BLUE = Color.rgb(57, 149, 239);
    private static final int PALE_BLUE = Color.rgb(211, 225, 242);
    private static final int PAGE = Color.rgb(239, 243, 248);
    private final ExecutorService network = Executors.newSingleThreadExecutor();
    private SharedPreferences prefs;
    private boolean detailsVisible;
    private List<ApiClient.QueueOption> availableQueues = new ArrayList<>();
    private TextView reportStatusView;
    private final SharedPreferences.OnSharedPreferenceChangeListener reportStatusListener = (sharedPreferences, key) -> {
        if (key != null && key.startsWith("last_upload_")) runOnUiThread(this::updateReportStatus);
    };

    @Override public void onCreate(Bundle state) {
        super.onCreate(state);
        prefs = getSharedPreferences(PREFS, MODE_PRIVATE);
        EndpointPreferences.loadAndMigrate(prefs);
        showHome();
    }

    @Override protected void onDestroy() {
        network.shutdownNow();
        super.onDestroy();
    }

    @Override protected void onResume() {
        super.onResume();
        updateReportStatus();
    }

    @Override protected void onStart() {
        super.onStart();
        prefs.registerOnSharedPreferenceChangeListener(reportStatusListener);
    }

    @Override protected void onStop() {
        prefs.unregisterOnSharedPreferenceChangeListener(reportStatusListener);
        super.onStop();
    }

    @Override public void onBackPressed() {
        if (detailsVisible) showHome(); else super.onBackPressed();
    }

    private void showHome() {
        detailsVisible = false;
        LinearLayout content = page();
        content.addView(hero());
        content.addView(connectionCard());
        content.addView(smsCard());
        content.addView(keepAliveCard());
        content.addView(debugCard());
        content.addView(tipCard());
        setContentView(scroll(content));
    }

    private LinearLayout hero() {
        LinearLayout hero = new LinearLayout(this);
        hero.setOrientation(LinearLayout.VERTICAL);
        hero.setPadding(dp(24), dp(22), dp(24), dp(22));
        hero.setBackgroundColor(PALE_BLUE);
        TextView title = label("健客短信接收器", 30, Color.WHITE, Typeface.BOLD);
        hero.addView(title, matchWrap());
        TextView subtitle = label("自动接收并上报短信验证码", 16, Color.WHITE, Typeface.NORMAL);
        subtitle.setPadding(0, dp(6), 0, 0);
        hero.addView(subtitle, matchWrap());
        return hero;
    }

    private View connectionCard() {
        LinearLayout card = card();
        TextView title = sectionTitle("上报服务连接");
        card.addView(title, matchWrap());
        LinearLayout row = new LinearLayout(this);
        row.setGravity(Gravity.CENTER_VERTICAL);
        TextView icon = label("⇄", 30, BLUE, Typeface.BOLD);
        row.addView(icon, size(dp(52), dp(60)));
        LinearLayout text = new LinearLayout(this);
        text.setOrientation(LinearLayout.VERTICAL);
        text.addView(label("配置服务地址和短信队列", 17, INK, Typeface.BOLD), matchWrap());
        String endpoint = EndpointPreferences.loadAndMigrate(prefs);
        TextView detail = label(endpoint, 13, MUTED, Typeface.NORMAL);
        detail.setPadding(0, dp(5), 0, 0);
        text.addView(detail, matchWrap());
        row.addView(text, weight(1));
        TextView dot = label("●", 24, prefs.getBoolean("connection_ok", false) ? Color.rgb(24, 190, 139) : Color.LTGRAY, Typeface.NORMAL);
        dot.setGravity(Gravity.CENTER);
        row.addView(dot, size(dp(42), dp(60)));
        row.setOnClickListener(v -> showConnectionDetails());
        card.addView(row, matchWrap());
        card.setOnClickListener(v -> showConnectionDetails());
        return card;
    }

    private View smsCard() {
        LinearLayout card = card();
        card.addView(sectionTitle("短信接收权限"), matchWrap());
        LinearLayout row = new LinearLayout(this);
        row.setGravity(Gravity.CENTER_VERTICAL);
        TextView state = label("允许读取短信并接收验证码", 16, INK, Typeface.NORMAL);
        row.addView(state, weight(1));
        Button grant = actionButton("授权");
        grant.setOnClickListener(v -> requestSmsPermission());
        row.addView(grant, size(dp(90), dp(48)));
        card.addView(row, matchWrap());
        reportStatusView = label("尚未上报短信", 13, MUTED, Typeface.NORMAL);
        reportStatusView.setPadding(0, dp(8), 0, 0);
        card.addView(reportStatusView, matchWrap());
        updateReportStatus();
        return card;
    }

    private void updateReportStatus() {
        if (reportStatusView == null || prefs == null) return;
        String status = prefs.getString("last_upload_status", "");
        long at = prefs.getLong("last_upload_at", 0L);
        int slot = prefs.getInt("last_upload_slot", 0);
        if ("SUCCESS".equals(status)) {
            reportStatusView.setText("最近上报成功（卡 " + (slot + 1) + "）" + (at > 0 ? " · " + android.text.format.DateFormat.format("MM-dd HH:mm:ss", at) : ""));
            reportStatusView.setTextColor(Color.rgb(24, 170, 125));
        } else if ("FAILED".equals(status)) {
            reportStatusView.setText("最近上报失败（卡 " + (slot + 1) + "） · " + prefs.getString("last_upload_error", "网络或服务端错误"));
            reportStatusView.setTextColor(Color.rgb(210, 75, 75));
        } else {
            reportStatusView.setText("尚未上报短信");
            reportStatusView.setTextColor(MUTED);
        }
    }

    private View keepAliveCard() {
        LinearLayout card = card();
        card.addView(sectionTitle("保活措施"), matchWrap());
        addSwitch(card, "boot_enabled", "开机启动", "允许系统启动后自动运行", true);
        addSwitch(card, "battery_optimized", "忽略电池优化", "建议设置为手动管理，保证后台稳定接收", true);
        addSwitch(card, "recent_tasks", "在最近任务列表中显示", "便于查看短信接收状态", true);
        addSwitch(card, "background_enabled", "后台保持连接", "持续保持上报服务连接", true);
        return card;
    }

    private View debugCard() {
        LinearLayout card = card();
        card.addView(sectionTitle("调试功能设置"), matchWrap());
        addSwitch(card, "debug_enabled", "输出调试日志", "记录连接和短信匹配状态", false);
        return card;
    }

    private View tipCard() {
        LinearLayout wrap = new LinearLayout(this);
        wrap.setOrientation(LinearLayout.VERTICAL);
        wrap.setPadding(dp(8), dp(8), dp(8), dp(24));
        wrap.addView(label("温馨提示", 20, INK, Typeface.BOLD), matchWrap());
        TextView tip = label("1. 请先配置上报服务连接并测试通过。\n2. 手机需要允许短信权限和后台运行。\n3. 同一通道按关键字匹配，避免验证码串线。", 14, MUTED, Typeface.NORMAL);
        tip.setPadding(0, dp(10), 0, 0);
        wrap.addView(tip, matchWrap());
        return wrap;
    }

    private void showConnectionDetails() {
        detailsVisible = true;
        LinearLayout content = page();
        LinearLayout toolbar = new LinearLayout(this);
        toolbar.setGravity(Gravity.CENTER_VERTICAL);
        toolbar.setPadding(dp(8), dp(8), dp(8), dp(8));
        TextView back = label("‹", 42, INK, Typeface.NORMAL);
        back.setGravity(Gravity.CENTER);
        back.setOnClickListener(v -> showHome());
        toolbar.addView(back, size(dp(52), dp(58)));
        TextView heading = label("上报服务连接", 22, INK, Typeface.BOLD);
        heading.setGravity(Gravity.CENTER);
        toolbar.addView(heading, weight(1));
        toolbar.addView(label("⋯", 28, MUTED, Typeface.BOLD), size(dp(52), dp(58)));
        content.addView(toolbar, matchWrap());

        LinearLayout card = card();
        TextView intro = label("连接配置", 25, INK, Typeface.BOLD);
        intro.setPadding(0, dp(4), 0, dp(16));
        card.addView(intro, matchWrap());
        EditText serverUrl = field(card, "服务 URL", EndpointPreferences.loadAndMigrate(prefs), "例如：http://rpa-platform-api.dev.jianke.com");
        serverUrl.setInputType(InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_VARIATION_URI);
        EditText deviceName = field(card, "设备名称", prefs.getString("device_name", android.os.Build.MODEL), "例如：仓库短信手机 A");
        EditText accessKey = field(card, "Access Key", prefs.getString("access_key", ""), "Web 管理端生成的 AK");
        EditText secretKey = field(card, "Secret Key", "", "仅在首次绑定或重新绑定时填写");
        secretKey.setInputType(InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_VARIATION_PASSWORD);
        Button bind = primaryButton(prefs.getString("device_token", "").isBlank() ? "绑定设备并加载队列" : "重新加载队列");
        card.addView(bind, matchWrap());

        TextView queueLabel = label("验证码队列", 16, INK, Typeface.BOLD);
        queueLabel.setPadding(0, dp(14), 0, dp(3));
        card.addView(queueLabel, matchWrap());
        Spinner queue = new Spinner(this);
        card.addView(queue, matchWrap());
        populateQueues(queue, new ArrayList<>());

        TextView simLabel = label("SIM 卡槽", 16, INK, Typeface.BOLD);
        simLabel.setPadding(0, dp(14), 0, dp(3));
        card.addView(simLabel, matchWrap());
        Spinner simSlot = new Spinner(this);
        ArrayAdapter<String> simAdapter = new ArrayAdapter<>(this, android.R.layout.simple_spinner_item, new String[]{"卡 1", "卡 2"});
        simAdapter.setDropDownViewResource(android.R.layout.simple_spinner_dropdown_item);
        simSlot.setAdapter(simAdapter);
        simSlot.setSelection(Math.max(0, Math.min(1, prefs.getInt("sim_slot", 0))));
        card.addView(simSlot, matchWrap());

        EditText phone = field(card, "手机号", prefs.getString("phone", ""), "例如：+8613800138000");
        phone.setInputType(3);
        EditText senderPattern = field(card, "发送方匹配", prefs.getString("sender_pattern", ".*"), "例如：拼多多");
        EditText keywords = field(card, "关键字", prefs.getString("keywords", "验证码"), "多个关键字用逗号分隔");
        keywords.setMinLines(2);
        simSlot.setOnItemSelectedListener(new AdapterView.OnItemSelectedListener() {
            @Override public void onItemSelected(AdapterView<?> parent, View view, int position, long id) {
                loadChannelProfile(position, phone, senderPattern, keywords, queue);
            }
            @Override public void onNothingSelected(AdapterView<?> parent) {}
        });
        TextView result = label(prefs.getBoolean("connection_ok", false) ? "设备已绑定，规则已启用" : "尚未完成设备绑定", 14, MUTED, Typeface.NORMAL);
        result.setPadding(0, dp(4), 0, dp(12));
        card.addView(result, matchWrap());
        bind.setOnClickListener(v -> bindAndLoad(serverUrl, deviceName, accessKey, secretKey, queue, result, bind));
        Button saveRuleButton = primaryButton("保存规则并启用上报");
        saveRuleButton.setOnClickListener(v -> saveRule(serverUrl, queue, simSlot, phone, senderPattern, keywords, result, saveRuleButton));
        card.addView(saveRuleButton, matchWrap());
        content.addView(card, matchWrap());

        TextView help = label("说明\n1. 先使用 Web 生成的 AK/SK 绑定设备。\n2. 绑定后从服务端加载并选择队列。\n3. 保存规则后，匹配短信会使用设备 Token 自动上报。", 15, MUTED, Typeface.NORMAL);
        help.setPadding(dp(10), dp(10), dp(10), dp(24));
        content.addView(help, matchWrap());
        setContentView(scroll(content));
        if (!prefs.getString("device_token", "").isBlank()) {
            loadQueues(serverUrl, prefs.getString("device_token", ""), queue, result, bind);
        }
    }

    private EditText field(LinearLayout card, String title, String value, String hint) {
        TextView label = label(title, 16, INK, Typeface.BOLD);
        label.setPadding(0, dp(9), 0, dp(3));
        card.addView(label, matchWrap());
        EditText input = input(hint);
        input.setText(value);
        input.setTextSize(17);
        card.addView(input, matchWrap());
        return input;
    }

    private ConnectionConfig endpointConfig(EditText serverUrl) {
        return new ConnectionConfig(serverUrl.getText().toString(), "binding", "验证码");
    }

    private void bindAndLoad(EditText serverUrl, EditText deviceName, EditText accessKey, EditText secretKey, Spinner queue, TextView result, Button button) {
        final ConnectionConfig endpoint;
        final String name = deviceName.getText().toString().trim();
        final String ak = accessKey.getText().toString().trim();
        final String sk = secretKey.getText().toString().trim();
        try {
            endpoint = endpointConfig(serverUrl);
            if (name.isBlank()) throw new IllegalArgumentException("请填写设备名称");
            if (prefs.getString("device_token", "").isBlank() || !sk.isBlank()) {
                if (ak.isBlank() || sk.isBlank()) throw new IllegalArgumentException("首次绑定需要填写 AK 和 SK");
            }
        } catch (Exception error) {
            showError(result, "配置有误：" + error.getMessage());
            return;
        }

        button.setEnabled(false);
        button.setText("绑定中…");
        result.setText("正在验证凭证并加载队列…");
        result.setTextColor(MUTED);
        network.execute(() -> {
            try {
                ApiClient api = new ApiClient(endpoint.baseUrl());
                String token = prefs.getString("device_token", "");
                String deviceId = prefs.getString("device_id", "");
                if (token.isBlank() || !sk.isBlank()) {
                    ApiClient.BindResult binding = api.bind(ak, sk, name);
                    token = binding.deviceToken();
                    deviceId = binding.deviceId();
                }
                List<ApiClient.QueueOption> queues = api.listQueues(token);
                String finalToken = token;
                String finalDeviceId = deviceId;
                runOnUiThread(() -> {
                    EndpointPreferences.save(prefs, endpoint.serverUrl());
                    prefs.edit()
                            .putString("device_name", name)
                            .putString("access_key", ak)
                            .putString("device_id", finalDeviceId)
                            .putString("device_token", finalToken)
                            .apply();
                    secretKey.setText("");
                    populateQueues(queue, queues);
                    button.setEnabled(true);
                    button.setText("重新加载队列");
                    result.setText("设备绑定成功，请选择队列并保存规则");
                    result.setTextColor(Color.rgb(24, 170, 125));
                });
            } catch (Exception error) {
                runOnUiThread(() -> {
                    button.setEnabled(true);
                    button.setText("绑定设备并加载队列");
                    showError(result, "绑定失败：" + error.getMessage());
                });
            }
        });
    }

    private void loadQueues(EditText serverUrl, String token, Spinner queue, TextView result, Button button) {
        final ConnectionConfig endpoint;
        try { endpoint = endpointConfig(serverUrl); }
        catch (Exception error) { showError(result, "配置有误：" + error.getMessage()); return; }
        button.setEnabled(false);
        network.execute(() -> {
            try {
                List<ApiClient.QueueOption> queues = new ApiClient(endpoint.baseUrl()).listQueues(token);
                runOnUiThread(() -> {
                    populateQueues(queue, queues);
                    button.setEnabled(true);
                    result.setText("已加载 " + queues.size() + " 个队列");
                    result.setTextColor(Color.rgb(24, 170, 125));
                });
            } catch (Exception error) {
                runOnUiThread(() -> {
                    button.setEnabled(true);
                    showError(result, "队列加载失败：" + error.getMessage());
                });
            }
        });
    }

    private void populateQueues(Spinner spinner, List<ApiClient.QueueOption> queues) {
        availableQueues = new ArrayList<>(queues);
        List<String> labels = new ArrayList<>();
        if (queues.isEmpty()) labels.add("暂无可用队列");
        else for (ApiClient.QueueOption queue : queues) labels.add(queue.toString());
        ArrayAdapter<String> adapter = new ArrayAdapter<>(this, android.R.layout.simple_spinner_item, labels);
        adapter.setDropDownViewResource(android.R.layout.simple_spinner_dropdown_item);
        spinner.setAdapter(adapter);
        String selectedQueueId = prefs.getString("queue_id", "");
        for (int index = 0; index < queues.size(); index++) {
            if (queues.get(index).queueId().equals(selectedQueueId)) spinner.setSelection(index);
        }
    }

    private void saveRule(EditText serverUrl, Spinner queue, Spinner simSlot, EditText phone, EditText senderPattern, EditText keywords, TextView result, Button button) {
        if (availableQueues.isEmpty() || queue.getSelectedItemPosition() >= availableQueues.size()) {
            showError(result, "请先绑定设备并选择队列");
            return;
        }
        ApiClient.QueueOption selectedQueue = availableQueues.get(queue.getSelectedItemPosition());
        final ConnectionConfig config;
        final String phoneNumber = phone.getText().toString().trim();
        final String sender = senderPattern.getText().toString().trim();
        final int slot = simSlot.getSelectedItemPosition();
        final String token = prefs.getString("device_token", "");
        try {
            config = new ConnectionConfig(serverUrl.getText().toString(), selectedQueue.queueId(), keywords.getText().toString());
            if (!config.isReady()) throw new IllegalArgumentException("至少填写一个关键字");
            if (!phoneNumber.matches("\\+[1-9]\\d{7,14}")) throw new IllegalArgumentException("手机号必须使用 E.164 格式");
            if (sender.isBlank()) throw new IllegalArgumentException("发送方不能为空");
            java.util.regex.Pattern.compile(sender);
            if (token.isBlank()) throw new IllegalArgumentException("设备尚未绑定");
        } catch (Exception error) {
            showError(result, "规则有误：" + error.getMessage());
            return;
        }

        button.setEnabled(false);
        button.setText("保存中…");
        network.execute(() -> {
            try {
                String channelId = new ApiClient(config.baseUrl()).createChannel(token, phoneNumber, selectedQueue.queueId(), sender, config.keywordList());
                runOnUiThread(() -> {
                    EndpointPreferences.save(prefs, config.serverUrl());
                    prefs.edit()
                            .putString("queue_id", selectedQueue.queueId())
                            .putString("queue_name", selectedQueue.queueName())
                            .putString("phone", phoneNumber)
                            .putString("sender_pattern", sender)
                            .putString("keywords", config.keywords())
                            .putString("channel_id", channelId)
                            .putInt("sim_slot", slot)
                            .putBoolean("connection_ok", true)
                            .apply();
                    saveChannelProfile(slot, phoneNumber, selectedQueue.queueId(), selectedQueue.queueName(), sender, config.keywords(), channelId);
                    button.setEnabled(true);
                    button.setText("保存规则并启用上报");
                    result.setText("规则已保存，短信自动上报已启用");
                    result.setTextColor(Color.rgb(24, 170, 125));
                });
            } catch (Exception error) {
                runOnUiThread(() -> {
                    button.setEnabled(true);
                    button.setText("保存规则并启用上报");
                    showError(result, "规则保存失败：" + error.getMessage());
                });
            }
        });
    }

    private void showError(TextView result, String text) {
        prefs.edit().putBoolean("connection_ok", false).apply();
        result.setText(text);
        result.setTextColor(Color.rgb(210, 75, 75));
    }

    private void saveChannelProfile(int slot, String phone, String queueId, String queueName, String sender, String keywords, String channelId) {
        try {
            JSONArray profiles = new JSONArray(prefs.getString("channel_profiles", "[]"));
            JSONArray updated = new JSONArray();
            JSONObject replacement = new JSONObject()
                    .put("slot", slot)
                    .put("phone", phone)
                    .put("queueId", queueId)
                    .put("queueName", queueName)
                    .put("senderPattern", sender)
                    .put("keywords", keywords)
                    .put("channelId", channelId);
            boolean replaced = false;
            for (int index = 0; index < profiles.length(); index++) {
                JSONObject profile = profiles.optJSONObject(index);
                if (profile == null || profile.optInt("slot", -1) == slot) {
                    if (!replaced) { updated.put(replacement); replaced = true; }
                } else {
                    updated.put(profile);
                }
            }
            if (!replaced) updated.put(replacement);
            prefs.edit().putString("channel_profiles", updated.toString()).apply();
        } catch (Exception ignored) {
            // Keep the legacy single-channel settings usable if old preferences are malformed.
        }
    }

    private void loadChannelProfile(int slot, EditText phone, EditText sender, EditText keywords, Spinner queue) {
        try {
            JSONArray profiles = new JSONArray(prefs.getString("channel_profiles", "[]"));
            for (int index = 0; index < profiles.length(); index++) {
                JSONObject profile = profiles.optJSONObject(index);
                if (profile == null || profile.optInt("slot", -1) != slot) continue;
                phone.setText(profile.optString("phone", ""));
                sender.setText(profile.optString("senderPattern", ".*"));
                keywords.setText(profile.optString("keywords", ""));
                String queueId = profile.optString("queueId", "");
                for (int queueIndex = 0; queueIndex < availableQueues.size(); queueIndex++) {
                    if (availableQueues.get(queueIndex).queueId().equals(queueId)) queue.setSelection(queueIndex);
                }
                return;
            }
        } catch (Exception ignored) {}
        if (slot == prefs.getInt("sim_slot", 0)) {
            phone.setText(prefs.getString("phone", ""));
            sender.setText(prefs.getString("sender_pattern", ".*"));
            keywords.setText(prefs.getString("keywords", "验证码"));
        } else {
            phone.setText("");
            sender.setText(".*");
            keywords.setText("验证码");
        }
    }

    private void addSwitch(LinearLayout parent, String preferenceKey, String title, String summary, boolean enabled) {
        LinearLayout row = new LinearLayout(this);
        row.setGravity(Gravity.CENTER_VERTICAL);
        row.setPadding(0, dp(7), 0, dp(7));
        LinearLayout texts = new LinearLayout(this);
        texts.setOrientation(LinearLayout.VERTICAL);
        texts.addView(label(title, 16, INK, Typeface.NORMAL), matchWrap());
        texts.addView(label(summary, 12, MUTED, Typeface.NORMAL), matchWrap());
        row.addView(texts, weight(1));
        Switch toggle = new Switch(this);
        toggle.setChecked(prefs.getBoolean(preferenceKey, enabled));
        toggle.setOnCheckedChangeListener((button, checked) -> prefs.edit().putBoolean(preferenceKey, checked).apply());
        row.addView(toggle, wrapWrap());
        parent.addView(row, matchWrap());
    }

    private LinearLayout page() {
        LinearLayout page = new LinearLayout(this);
        page.setOrientation(LinearLayout.VERTICAL);
        page.setBackgroundColor(PAGE);
        return page;
    }

    private ScrollView scroll(View child) {
        ScrollView scroll = new ScrollView(this);
        scroll.setFillViewport(true);
        scroll.setBackgroundColor(PAGE);
        scroll.addView(child, new ViewGroup.LayoutParams(-1, -2));
        return scroll;
    }

    private LinearLayout card() {
        LinearLayout card = new LinearLayout(this);
        card.setOrientation(LinearLayout.VERTICAL);
        card.setPadding(dp(18), dp(14), dp(18), dp(14));
        GradientDrawable background = new GradientDrawable();
        background.setColor(Color.WHITE);
        background.setCornerRadius(dp(14));
        card.setBackground(background);
        card.setElevation(dp(2));
        LinearLayout.LayoutParams params = new LinearLayout.LayoutParams(-1, -2);
        params.setMargins(dp(12), dp(8), dp(12), dp(4));
        card.setLayoutParams(params);
        return card;
    }

    private EditText input(String hint) {
        EditText input = new EditText(this);
        input.setHint(hint);
        input.setTextColor(INK);
        input.setHintTextColor(Color.rgb(160, 168, 178));
        input.setSingleLine(false);
        input.setPadding(0, dp(4), 0, dp(4));
        return input;
    }

    private Button actionButton(String text) {
        Button button = new Button(this);
        button.setText(text);
        button.setTextColor(BLUE);
        button.setAllCaps(false);
        return button;
    }

    private Button primaryButton(String text) {
        Button button = actionButton(text);
        button.setTextColor(Color.WHITE);
        button.setTextSize(17);
        GradientDrawable background = new GradientDrawable();
        background.setColor(BLUE);
        background.setCornerRadius(dp(28));
        button.setBackground(background);
        button.setPadding(dp(12), dp(4), dp(12), dp(4));
        return button;
    }

    private TextView sectionTitle(String text) { return label(text, 21, INK, Typeface.BOLD); }

    private TextView label(String text, int size, int color, int style) {
        TextView view = new TextView(this);
        view.setText(text);
        view.setTextSize(size);
        view.setTextColor(color);
        view.setTypeface(Typeface.DEFAULT, style);
        return view;
    }

    private int dp(int value) { return (int) (value * getResources().getDisplayMetrics().density + 0.5f); }
    private LinearLayout.LayoutParams matchWrap() { return new LinearLayout.LayoutParams(-1, -2); }
    private LinearLayout.LayoutParams wrapWrap() { return new LinearLayout.LayoutParams(-2, -2); }
    private LinearLayout.LayoutParams weight(float value) { return new LinearLayout.LayoutParams(0, -2, value); }
    private LinearLayout.LayoutParams size(int width, int height) { return new LinearLayout.LayoutParams(width, height); }

    private void requestSmsPermission() {
        if (android.os.Build.VERSION.SDK_INT >= 23) {
            requestPermissions(new String[]{Manifest.permission.RECEIVE_SMS, Manifest.permission.READ_SMS, Manifest.permission.READ_PHONE_STATE}, SMS_PERMISSION);
        }
    }
}
