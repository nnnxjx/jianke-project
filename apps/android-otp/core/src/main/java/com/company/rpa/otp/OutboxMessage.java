package com.company.rpa.otp;

public record OutboxMessage(String deviceId, String messageId, String channelId, String code, String sender, String content, String expiresAt) {
    public OutboxMessage(String deviceId, String messageId, String channelId, String code) {
        this(deviceId, messageId, channelId, code, "", "", null);
    }

    public String idempotencyKey() {
        return deviceId + ":" + messageId;
    }
}
