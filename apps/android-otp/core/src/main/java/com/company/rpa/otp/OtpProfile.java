package com.company.rpa.otp;

import java.util.ArrayList;
import java.util.Collections;
import java.util.List;

/**
 * One SMS matching rule. A phone number may have several profiles across
 * different queues; each profile still maps to exactly one queue and one
 * server-side channel.
 */
public record OtpProfile(
        String profileId,
        int slot,
        String phoneNumber,
        String queueId,
        String queueName,
        String senderPattern,
        String keywords,
        String channelId,
        boolean enabled,
        int configVersion,
        String serverUrl,
        String deviceId
) {
    public OtpProfile {
        if (profileId == null || profileId.isBlank()) throw new IllegalArgumentException("profileId is required");
        if (slot < 0) throw new IllegalArgumentException("slot must be non-negative");
        if (phoneNumber == null || !phoneNumber.matches("\\+[1-9]\\d{7,14}")) {
            throw new IllegalArgumentException("phoneNumber must use E.164 format");
        }
        if (queueId == null || queueId.isBlank()) throw new IllegalArgumentException("queueId is required");
        if (senderPattern == null || senderPattern.isBlank()) throw new IllegalArgumentException("senderPattern is required");
        keywords = keywords == null ? "" : keywords.trim();
        queueName = queueName == null ? "" : queueName.trim();
        channelId = channelId == null ? "" : channelId.trim();
        // Ownership is optional so profiles migrated from older App versions stay
        // usable until they are saved again under the current binding.
        serverUrl = serverUrl == null ? "" : serverUrl.trim();
        deviceId = deviceId == null ? "" : deviceId.trim();
    }

    public List<String> keywordList() {
        List<String> result = new ArrayList<>();
        for (String value : keywords.split("[,，\\n]")) {
            String keyword = value.trim();
            if (!keyword.isEmpty()) result.add(keyword);
        }
        return Collections.unmodifiableList(result);
    }

    public boolean isReady() {
        return !keywordList().isEmpty() && !channelId.isBlank();
    }
}
