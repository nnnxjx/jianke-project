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
    private String editingProfileId;
    private Integer editingProfileSlot;
    private final SharedPreferences.OnSharedPreferenceChangeListener reportStatusListener = (sharedPreferences, key) -> {
        if (key != null && (key.startsWith("last_upload_") || key.startsWith("last_route_"))) runOnUiThread(this::updateReportStatus);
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
        StringBuilder text = new StringBuilder();
        if ("SUCCESS".equals(status)) {
            text.append("最近上报成功（卡 ").append(slot + 1).append("）")
                    .append(at > 0 ? " · " + android.text.format.DateFormat.format("MM-dd HH:mm:ss", at) : "");
            reportStatusView.setTextColor(Color.rgb(24, 170, 125));
        } else if ("FAILED".equals(status)) {
            text.append("最近上报失败（卡 ").append(slot + 1).append("） · ")
                    .append(prefs.getString("last_upload_error", "网络或服务端错误"));
            reportStatusView.setTextColor(Color.rgb(210, 75, 75));
        } else {
            text.append("尚未上报短信");
            reportStatusView.setTextColor(MUTED);
        }
        // Routing conflicts are recorded by SmsReceiver and must stay visible
        // after the transient toast is gone.
        if ("CONFLICT".equals(prefs.getString("last_route_status", ""))
                && prefs.getLong("last_route_at", 0L) > at) {
            text.append("\n").append(prefs.getString("last_route_detail", "多条规则命中，未上报"));
            reportStatusView.setTextColor(Color.rgb(210, 75, 75));
        }
        reportStatusView.setText(text.toString());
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
        // Editing an existing rule must start on that rule's SIM slot, otherwise
        // saveRule would reject the (unchanged) slot as a mismatch.
        int initialSlot = editingProfileSlot != null ? editingProfileSlot : prefs.getInt("sim_slot", 0);
        simSlot.setSelection(Math.max(0, Math.min(1, initialSlot)));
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
        loadChannelProfile(simSlot.getSelectedItemPosition(), phone, senderPattern, keywords, queue);
        TextView result = label(prefs.getBoolean("connection_ok", false) ? "设备已绑定，规则已启用" : "尚未完成设备绑定", 14, MUTED, Typeface.NORMAL);
        result.setPadding(0, dp(4), 0, dp(12));
        card.addView(result, matchWrap());
        bind.setOnClickListener(v -> bindAndLoad(serverUrl, deviceName, accessKey, secretKey, queue, result, bind));
        Button saveRuleButton = primaryButton(editingProfileId == null ? "保存规则并启用上报" : "保存规则修改");
        saveRuleButton.setOnClickListener(v -> saveRule(serverUrl, queue, simSlot, phone, senderPattern, keywords, result, saveRuleButton, editingProfileId));
        card.addView(saveRuleButton, matchWrap());
        Button newRuleButton = actionButton("新增一条规则");
        newRuleButton.setOnClickListener(v -> {
            editingProfileId = null;
            editingProfileSlot = null;
            queue.setEnabled(true);
            phone.setText("");
            senderPattern.setText(".*");
            keywords.setText("验证码");
            saveRuleButton.setText("保存规则并启用上报");
            result.setText("填写新规则后保存；一个手机号可配置多个队列");
        });
        card.addView(newRuleButton, matchWrap());
        content.addView(card, matchWrap());
        content.addView(rulesCard());

        TextView help = label("说明\n1. 先使用 Web 生成的 AK/SK 绑定设备。\n2. 绑定后从服务端加载并选择队列。\n3. 保存规则后，匹配短信会使用设备 Token 自动上报。", 15, MUTED, Typeface.NORMAL);
        help.setPadding(dp(10), dp(10), dp(10), dp(24));
        content.addView(help, matchWrap());
        setContentView(scroll(content));
        if (!prefs.getString("device_token", "").isBlank()) {
            loadQueues(serverUrl, prefs.getString("device_token", ""), queue, result, bind);
        }
    }

    private View rulesCard() {
        LinearLayout card = card();
        card.addView(sectionTitle("已配置规则"), matchWrap());
        List<OtpProfile> profiles = ProfileStore.load(prefs);
        String configError = prefs.getString(ProfileStore.KEY_CONFIG_ERROR, "");
        if (!configError.isBlank()) {
            TextView warning = label(configError, 13, Color.rgb(210, 75, 75), Typeface.NORMAL);
            warning.setPadding(0, dp(6), 0, dp(2));
            card.addView(warning, matchWrap());
        }
        String currentServerUrl = EndpointPreferences.loadAndMigrate(prefs);
        String currentDeviceId = prefs.getString("device_id", "");
        ProfileMutations.ProfileCheck ownership = ProfileMutations.checkOwnership(profiles, currentServerUrl, currentDeviceId);
        if (!ownership.stale().isEmpty()) {
            String notice = "有 " + ownership.stale().size() + " 条规则属于旧服务或旧设备，已停止上报；请重新绑定设备后同步。";
            TextView warning = label(notice, 13, Color.rgb(210, 75, 75), Typeface.NORMAL);
            warning.setPadding(0, dp(6), 0, dp(2));
            card.addView(warning, matchWrap());
        }
        if (profiles.isEmpty()) {
            TextView empty = label("暂无规则。填写上方表单并保存以新增。", 14, MUTED, Typeface.NORMAL);
            empty.setPadding(0, dp(8), 0, dp(4));
            card.addView(empty, matchWrap());
            return card;
        }
        for (OtpProfile profile : profiles) {
            boolean stale = ProfileMutations.needsRebind(profile, currentServerUrl, currentDeviceId);
            String headText = "卡 " + (profile.slot() + 1) + " · " + profile.queueName() + " · " + (profile.enabled() ? "启用" : "停用");
            if (stale) headText = headText + " · 需重新绑定";
            TextView head = label(headText, 16, stale ? Color.rgb(210, 75, 75) : INK, Typeface.BOLD);
            head.setPadding(0, dp(8), 0, dp(2));
            card.addView(head, matchWrap());
            TextView detail = label("手机号 " + profile.phoneNumber() + " · 发送方 " + profile.senderPattern() + " · 关键字 " + profile.keywords(), 13, MUTED, Typeface.NORMAL);
            detail.setPadding(0, 0, 0, dp(2));
            card.addView(detail, matchWrap());
            TextView channel = label("channel " + (profile.channelId().isBlank() ? "未绑定" : profile.channelId()), 12, stale ? Color.rgb(210, 75, 75) : MUTED, Typeface.NORMAL);
            card.addView(channel, matchWrap());
            String last = prefs.getString("last_upload_status", "");
            String lastProfile = prefs.getString("last_upload_profileId", "");
            if (!last.isEmpty() && profile.profileId().equals(lastProfile)) {
                TextView state = label("最近上报 " + last + (last.equals("FAILED") ? "：" + prefs.getString("last_upload_error", "") : ""), 12,
                        last.equals("SUCCESS") ? Color.rgb(24, 170, 125) : Color.rgb(210, 75, 75), Typeface.NORMAL);
                card.addView(state, matchWrap());
            }
            LinearLayout actions = new LinearLayout(this);
            actions.setOrientation(LinearLayout.HORIZONTAL);
            Button toggle = actionButton(profile.enabled() ? "停用" : "启用");
            toggle.setOnClickListener(v -> {
                ProfileStore.setEnabled(prefs, profile.profileId(), !profile.enabled());
                showConnectionDetails();
            });
            actions.addView(toggle, wrapWrap());
            Button edit = actionButton("编辑");
            edit.setOnClickListener(v -> {
                editingProfileId = profile.profileId();
                editingProfileSlot = profile.slot();
                showConnectionDetails();
            });
            actions.addView(edit, wrapWrap());
            Button delete = actionButton("删除");
            delete.setOnClickListener(v -> deleteRule(profile));
            actions.addView(delete, wrapWrap());
            card.addView(actions, matchWrap());
            if (stale) {
                Button sync = primaryButton("同步到当前设备");
                sync.setOnClickListener(v -> syncProfile(profile));
                card.addView(sync, matchWrap());
            }
        }
        return card;
    }

    /**
     * Re-creates a stale rule's channel under the current service URL and device
     * identity, so the old channel owned by the previous binding is never used.
     */
    private void syncProfile(OtpProfile profile) {
        final String serverUrl = EndpointPreferences.loadAndMigrate(prefs);
        final String deviceId = prefs.getString("device_id", "");
        final String token = prefs.getString("device_token", "");
        if (token.isBlank() || deviceId.isBlank()) {
            android.widget.Toast.makeText(this, "请先重新绑定设备并加载队列", android.widget.Toast.LENGTH_LONG).show();
            return;
        }
        network.execute(() -> {
            try {
                ApiClient api = new ApiClient(serverUrl);
                String channelId = api.createChannel(
                        token, profile.phoneNumber(), profile.queueId(),
                        profile.senderPattern(), profile.keywordList());
                // Changing only the service URL keeps the same device identity, so
                // the old channel can be retired; this preserves "one active channel
                // per phone + queue". A rebind to another device cannot retire it.
                if (!profile.channelId().isBlank()
                        && !profile.channelId().equals(channelId)
                        && profile.deviceId().trim().equals(deviceId.trim())) {
                    try {
                        api.retireChannel(token, profile.channelId());
                    } catch (Exception ignored) {
                        // Best effort: the new channel is already active.
                    }
                }
                OtpProfile migrated = new OtpProfile(
                        profile.profileId(), profile.slot(), profile.phoneNumber(), profile.queueId(),
                        profile.queueName(), profile.senderPattern(), profile.keywords(), channelId,
                        profile.enabled(), profile.configVersion() + 1, serverUrl, deviceId);
                runOnUiThread(() -> {
                    ProfileStore.upsert(prefs, migrated);
                    android.widget.Toast.makeText(getApplicationContext(), "规则已同步到当前设备", android.widget.Toast.LENGTH_SHORT).show();
                    showConnectionDetails();
                });
            } catch (Exception error) {
                String code = error instanceof ApiClient.ApiException
                        ? ((ApiClient.ApiException) error).code()
                        : error.getMessage();
                runOnUiThread(() -> android.widget.Toast.makeText(
                        getApplicationContext(), "同步失败：" + explainApiError(code), android.widget.Toast.LENGTH_LONG).show());
            }
        });
    }

    private void deleteRule(OtpProfile profile) {
        ProfileStore.remove(prefs, profile.profileId());
        if (editingProfileId != null && editingProfileId.equals(profile.profileId())) {
            editingProfileId = null;
            editingProfileSlot = null;
        }
        final String channelId = profile.channelId();
        final String token = prefs.getString("device_token", "");
        final String baseUrl = EndpointPreferences.loadAndMigrate(prefs);
        if (!channelId.isBlank() && !token.isBlank()) {
            network.execute(() -> {
                try {
                    new ApiClient(baseUrl).retireChannel(token, channelId);
                } catch (Exception error) {
                    String code = error instanceof ApiClient.ApiException
                            ? ((ApiClient.ApiException) error).code()
                            : error.getMessage();
                    if (!"CHANNEL_NOT_FOUND".equals(code)) {
                        // The local rule is gone; surface the server-side failure
                        // instead of silently leaving an active channel behind.
                        runOnUiThread(() -> android.widget.Toast.makeText(
                                getApplicationContext(),
                                "通道退役失败：" + explainApiError(code) + "，本地规则已删除",
                                android.widget.Toast.LENGTH_LONG).show());
                    }
                }
            });
        }
        showConnectionDetails();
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
                    // Switching service URL or device invalidates saved rule ownership;
                    // rebuild right away so "同步到当前设备" appears without leaving.
                    ProfileMutations.ProfileCheck ownership = ProfileMutations.checkOwnership(
                            ProfileStore.load(prefs), endpoint.serverUrl(), finalDeviceId);
                    if (!ownership.stale().isEmpty()) {
                        showConnectionDetails();
                    }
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
        saveRule(serverUrl, queue, simSlot, phone, senderPattern, keywords, result, button, null);
    }

    private void saveRule(EditText serverUrl, Spinner queue, Spinner simSlot, EditText phone, EditText senderPattern, EditText keywords, TextView result, Button button, String editingProfileId) {
        final OtpProfile editing = editingProfileId == null ? null : findProfile(editingProfileId);
        int queuePosition = queue.getSelectedItemPosition();
        boolean queueSelected = !availableQueues.isEmpty() && queuePosition >= 0 && queuePosition < availableQueues.size();
        if (editing == null && !queueSelected) {
            showError(result, "请先绑定设备并选择队列");
            return;
        }
        ApiClient.QueueOption selectedQueue = queueSelected ? availableQueues.get(queuePosition) : null;
        // Phone number and queue are immutable for an existing channel; editing
        // must keep the channel's own queue instead of the spinner selection.
        final String queueId = editing != null ? editing.queueId() : selectedQueue.queueId();
        final String queueName = editing != null ? editing.queueName() : selectedQueue.queueName();
        final ConnectionConfig config;
        final String phoneNumber = phone.getText().toString().trim();
        final String sender = senderPattern.getText().toString().trim();
        final int slot = simSlot.getSelectedItemPosition();
        final String token = prefs.getString("device_token", "");
        try {
            config = new ConnectionConfig(serverUrl.getText().toString(), queueId, keywords.getText().toString());
            if (!config.isReady()) throw new IllegalArgumentException("至少填写一个关键字");
            if (!phoneNumber.matches("\\+[1-9]\\d{7,14}")) throw new IllegalArgumentException("手机号必须使用 E.164 格式");
            if (sender.isBlank()) throw new IllegalArgumentException("发送方不能为空");
            java.util.regex.Pattern.compile(sender);
            if (token.isBlank()) throw new IllegalArgumentException("设备尚未绑定");
            if (editing != null && slot != editing.slot()) throw new IllegalArgumentException("编辑规则不能更换卡槽");
        } catch (Exception error) {
            showError(result, "规则有误：" + error.getMessage());
            return;
        }

        button.setEnabled(false);
        button.setText("保存中…");
        network.execute(() -> {
            try {
                ApiClient api = new ApiClient(config.baseUrl());
                String channelId;
                int version;
                String profileId;
                // A rule saved under another service/device cannot be PATCHed: its
                // channelId belongs to the previous binding, so create a new one.
                boolean rebind = editing != null
                        && ProfileMutations.needsRebind(editing, config.serverUrl(), prefs.getString("device_id", ""));
                if (editing != null && !editing.channelId().isBlank() && !rebind) {
                    // Editing keeps the same channel; only edited rules are PATCHed
                    // so codeRegex and TTL configured on the server stay intact.
                    api.updateChannel(token, editing.channelId(), sender, config.keywordList());
                    channelId = editing.channelId();
                    version = editing.configVersion() + 1;
                    profileId = editing.profileId();
                } else {
                    channelId = api.createChannel(token, phoneNumber, queueId, sender, config.keywordList());
                    version = editing == null ? 1 : editing.configVersion() + 1;
                    profileId = editing != null ? editing.profileId() : ProfileStore.newProfileId();
                    // Saving a stale rule while still on the same device leaves an
                    // unused old channel behind; retire it best-effort.
                    if (editing != null && !editing.channelId().isBlank()
                            && !editing.channelId().equals(channelId)
                            && editing.deviceId().trim().equals(prefs.getString("device_id", "").trim())) {
                        try {
                            api.retireChannel(token, editing.channelId());
                        } catch (Exception ignored) {
                            // Best effort: the new channel is already active.
                        }
                    }
                }
                final OtpProfile profile = new OtpProfile(profileId, slot, phoneNumber, queueId, queueName, sender, config.keywords(), channelId, true, version, config.serverUrl(), prefs.getString("device_id", ""));
                runOnUiThread(() -> {
                    EndpointPreferences.save(prefs, config.serverUrl());
                    ProfileStore.upsert(prefs, profile);
                    prefs.edit().putBoolean("connection_ok", true).apply();
                    this.editingProfileId = null;
                    this.editingProfileSlot = null;
                    button.setEnabled(true);
                    button.setText("保存规则并启用上报");
                    result.setText("规则已保存，短信自动上报已启用");
                    result.setTextColor(Color.rgb(24, 170, 125));
                    showConnectionDetails();
                });
            } catch (Exception error) {
                runOnUiThread(() -> {
                    button.setEnabled(true);
                    button.setText("保存规则并启用上报");
                    String code = error instanceof ApiClient.ApiException ? ((ApiClient.ApiException) error).code() : error.getMessage();
                    showError(result, "规则保存失败：" + explainApiError(code));
                });
            }
        });
    }

    private OtpProfile findProfile(String profileId) {
        for (OtpProfile profile : ProfileStore.load(prefs)) {
            if (profile.profileId().equals(profileId)) return profile;
        }
        return null;
    }

    private void showError(TextView result, String text) {
        // Temporary UI/network failures must not disable a working report rule.
        result.setText(text);
        result.setTextColor(Color.rgb(210, 75, 75));
    }

    /** Turns stable API codes into actionable Chinese messages for field use. */
    private static String explainApiError(String code) {
        if (code == null || code.isBlank()) return "未知错误";
        switch (code) {
            case "HTTP_404":
                return "接口不存在，服务端可能未部署最新版本";
            case "HTTP_401":
                return "设备凭证无效，请重新绑定";
            case "HTTP_403":
                return "无权操作该通道";
            case "HTTP_422":
                return "请求参数不合法";
            case "HTTP_500":
                return "服务端错误，请稍后重试";
            case "QUEUE_NOT_FOUND":
                return "目标服务上不存在该队列，请先在 Web 创建";
            case "CHANNEL_NOT_FOUND":
                return "通道不存在，请重新新增规则或点「同步到当前设备」";
            case "CHANNEL_RETIRED":
                return "通道已退役，请重新新增规则";
            case "DEVICE_CHANNEL_FORBIDDEN":
                return "通道属于其他设备，请点「同步到当前设备」";
            case "DEVICE_TOKEN_INVALID":
                return "设备凭证无效，请重新绑定";
            case "IDEMPOTENCY_CONFLICT":
                return "重复短信内容不一致";
            default:
                return code;
        }
    }

    private void showError(TextView result, String text, boolean disableReporting) {
        showError(result, text);
        if (disableReporting) prefs.edit().putBoolean("connection_ok", false).apply();
    }

    private void loadChannelProfile(int slot, EditText phone, EditText sender, EditText keywords, Spinner queue) {
        OtpProfile editing = editingProfileId == null ? null : findProfile(editingProfileId);
        // Queue is part of the server-side channel and cannot be changed by edit.
        if (queue != null) queue.setEnabled(editing == null);
        for (OtpProfile profile : ProfileStore.load(prefs)) {
            boolean match = editing != null ? profile.profileId().equals(editing.profileId()) : profile.slot() == slot;
            if (!match) continue;
            phone.setText(profile.phoneNumber());
            sender.setText(profile.senderPattern());
            keywords.setText(profile.keywords());
            for (int queueIndex = 0; queueIndex < availableQueues.size(); queueIndex++) {
                if (availableQueues.get(queueIndex).queueId().equals(profile.queueId())) queue.setSelection(queueIndex);
            }
            return;
        }
        phone.setText(prefs.getString("phone", ""));
        sender.setText(prefs.getString("sender_pattern", ".*"));
        keywords.setText(prefs.getString("keywords", "验证码"));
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

    @Override public void onRequestPermissionsResult(int requestCode, String[] permissions, int[] grantResults) {
        super.onRequestPermissionsResult(requestCode, permissions, grantResults);
        if (requestCode != SMS_PERMISSION) return;
        boolean granted = grantResults.length > 0;
        for (int result : grantResults) {
            if (result != android.content.pm.PackageManager.PERMISSION_GRANTED) { granted = false; break; }
        }
        prefs.edit().putBoolean("sms_permission_granted", granted).apply();
        showHome();
        if (!granted) {
            android.widget.Toast.makeText(this, "未获得短信权限，无法采集验证码", android.widget.Toast.LENGTH_LONG).show();
        }
    }

    private void requestSmsPermission() {
        if (android.os.Build.VERSION.SDK_INT >= 23) {
            requestPermissions(new String[]{Manifest.permission.RECEIVE_SMS, Manifest.permission.READ_SMS, Manifest.permission.READ_PHONE_STATE}, SMS_PERMISSION);
        }
    }
}
