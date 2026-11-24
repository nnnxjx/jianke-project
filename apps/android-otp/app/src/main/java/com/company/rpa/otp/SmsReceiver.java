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

import com.company.rpa.otp.SmsRouter.RouteResult;

import java.util.List;

public class SmsReceiver extends BroadcastReceiver {
    private static final String PREFS = "otp_settings";
    /** AOSP puts the subscription id under "subscription". */
    private static final String EXTRA_SUBSCRIPTION = "subscription";
    /** Several OEM ROMs add this extra instead. */
    private static final String EXTRA_SUBSCRIPTION_INDEX = "android.telephony.extra.SUBSCRIPTION_INDEX";

    @Override public void onReceive(Context context, Intent intent) {
        if (!Telephony.Sms.Intents.SMS_RECEIVED_ACTION.equals(intent.getAction())) return;
        android.telephony.SmsMessage[] messages = Telephony.Sms.Intents.getMessagesFromIntent(intent);
        if (messages == null || messages.length == 0) return;
        String sender = messages[0].getDisplayOriginatingAddress();
        StringBuilder body = new StringBuilder();
        long receivedAt = messages[0].getTimestampMillis();
        for (android.telephony.SmsMessage message : messages) body.append(message.getMessageBody());

        SharedPreferences prefs = context.getSharedPreferences(PREFS, Context.MODE_PRIVATE);
        boolean debug = prefs.getBoolean("debug_enabled", false);

        int subscriptionId = intent.getIntExtra(EXTRA_SUBSCRIPTION, SubscriptionManager.INVALID_SUBSCRIPTION_ID);
        if (subscriptionId < 0) {
            subscriptionId = intent.getIntExtra(EXTRA_SUBSCRIPTION_INDEX, SubscriptionManager.INVALID_SUBSCRIPTION_ID);
        }
        int slot = simSlot(context, subscriptionId);
        if (slot < 0) {
            // Unknown SIM cannot be safely routed; do not guess slot 0.
            if (debug) showUploadToast(context, "未识别到 SIM 卡槽，短信已忽略");
            return;
        }

        String token = prefs.getString("device_token", "");
        if (!prefs.getBoolean("connection_ok", false) || token.isBlank()) return;

        // Profiles saved against another service URL or device identity would
        // upload to a channel owned by the old binding (403), so route only the
        // rules that still belong to the current service and device.
        ProfileMutations.ProfileCheck ownership = ProfileMutations.checkOwnership(
                ProfileStore.load(prefs),
                EndpointPreferences.loadAndMigrate(prefs),
                prefs.getString("device_id", ""));
        RouteResult route = SmsRouter.route(slot, ownership.usable(), sender, body.toString());
        if (route.kind() == SmsRouter.Kind.NONE) {
            if (debug) showUploadToast(context, "卡 " + (slot + 1) + " 无规则命中：" + route.reason());
            return;
        }

        if (route.kind() == SmsRouter.Kind.CONFLICT) {
            StringBuilder names = new StringBuilder();
            for (OtpProfile matched : route.matched()) {
                if (names.length() > 0) names.append("、");
                names.append(matched.queueName().isBlank() ? matched.channelId() : matched.queueName());
            }
            String detail = "多条规则命中，未上报：" + names;
            prefs.edit().putString("last_route_status", "CONFLICT").putString("last_route_detail", detail).putLong("last_route_at", System.currentTimeMillis()).apply();
            showUploadToast(context, detail);
            return;
        }

        // Fixed snapshot: profile is immutable; edits during upload cannot change it.
        final OtpProfile selected = route.only();
        final String uploadSender = sender == null ? "" : sender;
        PendingResult pending = goAsync();
        new Thread(() -> {
            try {
                String baseUrl = EndpointPreferences.loadAndMigrate(prefs);
                String idempotencyKey = "sms-" + receivedAt + "-" + Integer.toUnsignedString((uploadSender + "\n" + body).hashCode(), 16);
                new ApiClient(baseUrl).uploadMessage(token, idempotencyKey, selected.channelId(), uploadSender, body.toString());
                writeResult(prefs, "SUCCESS", "", selected, "last_upload_");
                showUploadToast(context, "短信上报成功（卡 " + (selected.slot() + 1) + "）");
            } catch (Exception error) {
                String message = error.getMessage() == null ? error.getClass().getSimpleName() : error.getMessage();
                writeResult(prefs, "FAILED", message, selected, "last_upload_");
                showUploadToast(context, "短信上报失败：" + message);
            } finally {
                pending.finish();
            }
        }, "otp-message-upload").start();
    }

    private static void writeResult(SharedPreferences prefs, String status, String error, OtpProfile profile, String prefix) {
        prefs.edit()
                .putString(prefix + "status", status)
                .putString(prefix + "error", error)
                .putString(prefix + "profileId", profile.profileId())
                .putInt(prefix + "slot", profile.slot())
                .putLong(prefix + "at", System.currentTimeMillis())
                .apply();
    }

    private static int simSlot(Context context, int subscriptionId) {
        if (subscriptionId < 0) return -1;
        try {
            SubscriptionManager manager = (SubscriptionManager) context.getSystemService(Context.TELEPHONY_SUBSCRIPTION_SERVICE);
            if (manager != null) {
                SubscriptionInfo info = manager.getActiveSubscriptionInfo(subscriptionId);
                if (info != null) return info.getSimSlotIndex();
            }
        } catch (SecurityException ignored) {}
        return -1;
    }

    private static void showUploadToast(Context context, String message) {
        new Handler(Looper.getMainLooper()).post(() -> Toast.makeText(context.getApplicationContext(), message, Toast.LENGTH_LONG).show());
    }
}
