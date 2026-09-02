package com.company.rpa.otp;

import java.util.List;
import java.util.regex.Pattern;

public record OtpRule(
        String phoneNumber,
        String senderPattern,
        List<String> keywordPatterns,
        int ttlSeconds
) {
    /** Compatibility constructor for clients compiled with the old regex field. */
    public OtpRule(String phoneNumber, String senderPattern, List<String> keywordPatterns, Pattern ignoredCodePattern, int ttlSeconds) {
        this(phoneNumber, senderPattern, keywordPatterns, ttlSeconds);
    }

    public OtpRule {
        if (phoneNumber == null || !phoneNumber.matches("\\+[1-9]\\d{7,14}")) {
            throw new IllegalArgumentException("phoneNumber must use E.164 format");
        }
        if (senderPattern == null || senderPattern.isBlank()) {
            throw new IllegalArgumentException("senderPattern is required");
        }
        if (keywordPatterns == null || keywordPatterns.isEmpty() || keywordPatterns.stream().anyMatch(String::isBlank)) {
            throw new IllegalArgumentException("keywordPatterns are required");
        }
        if (ttlSeconds <= 0) {
            throw new IllegalArgumentException("invalid OTP rule");
        }
    }

    public String matchMode() {
        return "CHANNEL_SERIAL";
    }
}
