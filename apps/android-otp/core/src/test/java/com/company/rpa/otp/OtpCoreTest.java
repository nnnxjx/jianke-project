package com.company.rpa.otp;

import java.util.List;
import java.util.regex.Pattern;

public final class OtpCoreTest {
    private static final OtpRule RULE = new OtpRule(
            "+8613800138000",
            "拼多多",
            List.of("验证码", "拼多多管理后台"),
            Pattern.compile("(?<!\\d)\\d{6}(?!\\d)"),
            600
    );

    public static void main(String[] args) {
        matchesValidMessage();
        rejectsWrongKeyword();
        rejectsInvalidPhone();
        createsStableIdempotencyKey();
        validatesConnectionConfig();
        acceptsIngressServerUrl();
        rejectsInvalidConnectionUrl();
        System.out.println("7 Android OTP core tests passed");
    }

    private static void matchesValidMessage() {
        var parsed = OtpMessageParser.parse("拼多多", "【拼多多】验证码：609992，拼多多管理后台登录。", RULE);
        check(parsed.code() == null, "code should not be extracted");
        check("CHANNEL_SERIAL".equals(RULE.matchMode()), "mode should be serial");
    }

    private static void rejectsWrongKeyword() {
        expectFailure(() -> OtpMessageParser.parse("拼多多", "物流通知：609992", RULE));
    }

    private static void rejectsInvalidPhone() {
        expectFailure(() -> new OtpRule("13800138000", "拼多多", List.of("验证码"), Pattern.compile("\\d{6}"), 600));
    }

    private static void createsStableIdempotencyKey() {
        check("device-1:sms-1".equals(new OutboxMessage("device-1", "sms-1", "ch-1", "609992").idempotencyKey()), "idempotency key");
    }

    private static void validatesConnectionConfig() {
        var config = new ConnectionConfig("http://127.0.0.1:8000/", "otp_sms", "验证码, 拼多多");
        check("http://127.0.0.1:8000".equals(config.baseUrl()), "base URL");
        check(config.keywordList().size() == 2, "keyword list");
        check(config.isReady(), "config should be ready");
    }

    private static void acceptsIngressServerUrl() {
        var config = new ConnectionConfig("http://rpa-platform-api.dev.jianke.com", "otp_sms", "验证码");
        check("http://rpa-platform-api.dev.jianke.com".equals(config.baseUrl()), "ingress URL");
    }

    private static void rejectsInvalidConnectionUrl() {
        expectFailure(() -> new ConnectionConfig("172.17.22.29:8000", "otp_sms", "验证码"));
    }

    private static void expectFailure(Runnable action) {
        try {
            action.run();
            throw new AssertionError("expected failure");
        } catch (IllegalArgumentException expected) {
            // expected
        }
    }

    private static void check(boolean condition, String message) {
        if (!condition) throw new AssertionError(message);
    }
}
