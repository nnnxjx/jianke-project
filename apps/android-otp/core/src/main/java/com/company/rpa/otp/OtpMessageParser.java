package com.company.rpa.otp;

public final class OtpMessageParser {
    private OtpMessageParser() {}

    public static ParsedOtp parse(String sender, String body, OtpRule rule) {
        if (!sender.matches("(?i).*" + rule.senderPattern() + ".*")) {
            throw new IllegalArgumentException("sender does not match");
        }
        for (String keyword : rule.keywordPatterns()) {
            if (!body.contains(keyword)) {
                throw new IllegalArgumentException("keyword does not match");
            }
        }
        return new ParsedOtp(null);
    }
}
