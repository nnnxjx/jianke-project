package com.company.rpa.otp;

import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;
import android.content.SharedPreferences;
import android.provider.Telephony;
import android.telephony.SubscriptionInfo;
import android.telephony.SubscriptionManager;
import android.os.Handler;
import android.os.Looper;
import android.widget.Toast;
import org.json.JSONArray;
import org.json.JSONObject;

import java.util.ArrayList;
import java.util.List;
import java.util.regex.Pattern;

public class SmsReceiver extends BroadcastReceiver {
    @Override public void onReceive(Context context, Intent intent) {
        if (!Telephony.Sms.Intents.SMS_RECEIVED_ACTION.equals(intent.getAction())) return;
        android.telephony.SmsMessage[] messages = Telephony.Sms.Intents.getMessagesFromIntent(intent);
        if (messages == null || messages.length == 0) return;
        String sender = messages[0].getDisplayOriginatingAddress();
        StringBuilder body = new StringBuilder();
        long receivedAt = messages[0].getTimestampMillis();
        for (android.telephony.SmsMessage message : messages) body.append(message.getMessageBody());

        SharedPreferences prefs = context.getSharedPreferences("otp_settings", Context.MODE_PRIVATE);
        String token = prefs.getString("device_token", "");
        int subscriptionId = intent.getIntExtra("android.telephony.extra.SUBSCRIPTION_INDEX", SubscriptionManager.INVALID_SUBSCRIPTION_ID);
        int slot = simSlot(context, subscriptionId);
        Profile profile = profileFor(prefs, slot);
        if (profile == null) {
            if (hasProfiles(prefs)) return;
            profile = new Profile(
                    prefs.getInt("sim_slot", 0),
                    prefs.getString("channel_id", ""),
                    prefs.getString("queue_id", ""),
                    prefs.getString("keywords", ""),
                    prefs.getString("sender_pattern", ".*"));
        }
        if (!prefs.getBoolean("connection_ok", false) || token.isBlank() || profile.channelId.isBlank()) return;
        if (!matches(profile.senderPattern, profile.keywords, sender, body.toString())) return;
        final Profile selectedProfile = profile;

        PendingResult pending = goAsync();
        new Thread(() -> {
            try {
                ConnectionConfig config = new ConnectionConfig(
                        EndpointPreferences.loadAndMigrate(prefs),
                        selectedProfile.queueId,
                        selectedProfile.keywords
                );
                String idempotencyKey = "sms-" + receivedAt + "-" + Integer.toUnsignedString((sender + "\n" + body).hashCode(), 16);
                new ApiClient(config.baseUrl()).uploadMessage(token, idempotencyKey, selectedProfile.channelId, sender, body.toString());
                prefs.edit().putString("last_upload_status", "SUCCESS").putString("last_upload_error", "").putInt("last_upload_slot", selectedProfile.slot).putLong("last_upload_at", System.currentTimeMillis()).apply();
                showUploadToast(context, "短信上报成功（卡 " + (selectedProfile.slot + 1) + "）");
            } catch (Exception error) {
                prefs.edit().putString("last_upload_status", "FAILED").putString("last_upload_error", error.getMessage() == null ? error.getClass().getSimpleName() : error.getMessage()).putInt("last_upload_slot", selectedProfile.slot).putLong("last_upload_at", System.currentTimeMillis()).apply();
                showUploadToast(context, "短信上报失败：" + (error.getMessage() == null ? "网络或服务端错误" : error.getMessage()));
            } finally {
                pending.finish();
            }
        }, "otp-message-upload").start();
    }

    static boolean matches(SharedPreferences prefs, String sender, String body) {
        try {
            return matches(prefs.getString("sender_pattern", ".*"), prefs.getString("keywords", ""), sender, body);
        } catch (Exception ignored) {
            return false;
        }
    }

    private static boolean matches(String senderPattern, String keywordSource, String sender, String body) {
        if (!Pattern.compile(senderPattern, Pattern.CASE_INSENSITIVE).matcher(sender).find()) return false;
        List<String> keywords = splitKeywords(keywordSource);
        return !keywords.isEmpty() && keywords.stream().allMatch(body::contains);
    }

    private static Profile profileFor(SharedPreferences prefs, int slot) {
        try {
            JSONArray profiles = new JSONArray(prefs.getString("channel_profiles", "[]"));
            for (int index = 0; index < profiles.length(); index++) {
                JSONObject item = profiles.optJSONObject(index);
                if (item != null && item.optInt("slot", -1) == slot) {
                    return new Profile(slot, item.optString("channelId"), item.optString("queueId"), item.optString("keywords"), item.optString("senderPattern", ".*"));
                }
            }
        } catch (Exception ignored) {}
        return null;
    }

    private static boolean hasProfiles(SharedPreferences prefs) {
        try { return new JSONArray(prefs.getString("channel_profiles", "[]")).length() > 0; }
        catch (Exception ignored) { return false; }
    }

    private static int simSlot(Context context, int subscriptionId) {
        if (subscriptionId < 0) return 0;
        try {
            SubscriptionManager manager = (SubscriptionManager) context.getSystemService(Context.TELEPHONY_SUBSCRIPTION_SERVICE);
            if (manager != null) {
                SubscriptionInfo info = manager.getActiveSubscriptionInfo(subscriptionId);
                if (info != null) return info.getSimSlotIndex();
            }
        } catch (SecurityException ignored) {}
        return 0;
    }

    private static void showUploadToast(Context context, String message) {
        new Handler(Looper.getMainLooper()).post(() -> Toast.makeText(context.getApplicationContext(), message, Toast.LENGTH_LONG).show());
    }

    private static final class Profile {
        final int slot;
        final String channelId;
        final String queueId;
        final String keywords;
        final String senderPattern;

        Profile(int slot, String channelId, String queueId, String keywords, String senderPattern) {
            this.slot = slot;
            this.channelId = channelId;
            this.queueId = queueId;
            this.keywords = keywords;
            this.senderPattern = senderPattern;
        }
    }

    private static List<String> splitKeywords(String source) {
        List<String> result = new ArrayList<>();
        for (String value : source.split("[,，\\n]")) {
            String keyword = value.trim();
            if (!keyword.isBlank()) result.add(keyword);
        }
        return result;
    }
}
