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
        routesZeroOneAndMultipleMatches();
        isolatesSimSlotsAndDisabledProfiles();
        survivesInvalidPatternAndNullSender();
        migratesLegacyProfileOnce();
        upsertsProfileByStableId();
        detectsStaleProfileOwnership();
        System.out.println("13 Android OTP core tests passed");
    }

    private static OtpProfile profile(String id, int slot, String sender, String keywords) {
        return new OtpProfile(id, slot, "+8613800138000", "queue-" + id, "队列" + id, sender, keywords, "ch-" + id, true, 1, "http://server-a", "device-a");
    }

    private static void routesZeroOneAndMultipleMatches() {
        OtpProfile first = profile("p1", 0, "拼多多", "验证码");
        OtpProfile second = profile("p2", 0, "拼多多", "验证码,后台");
        String body = "【拼多多】验证码 609992，后台登录";

        check(SmsRouter.route(0, List.of(first), "拼多多", body).kind() == SmsRouter.Kind.SINGLE, "single match");
        check("p1".equals(SmsRouter.route(0, List.of(first), "拼多多", body).only().profileId()), "single profile id");
        check(SmsRouter.route(0, List.of(first, second), "拼多多", body).kind() == SmsRouter.Kind.CONFLICT, "multiple matches -> conflict");
        check(SmsRouter.route(0, List.of(first), "拼多多", "物流通知").kind() == SmsRouter.Kind.NONE, "zero match");
        check(SmsRouter.route(0, List.of(), "拼多多", body).kind() == SmsRouter.Kind.NONE, "no rules");
    }

    private static void isolatesSimSlotsAndDisabledProfiles() {
        OtpProfile slot0 = profile("p1", 0, "拼多多", "验证码");
        OtpProfile slot1 = profile("p2", 1, "拼多多", "验证码");
        OtpProfile disabled = new OtpProfile("p3", 0, "+8613800138000", "queue-3", "q3", "拼多多", "验证码", "ch-3", false, 1, "http://server-a", "device-a");
        String body = "【拼多多】验证码 609992";

        check(SmsRouter.route(1, List.of(slot0), "拼多多", body).kind() == SmsRouter.Kind.NONE, "slot isolation");
        check(SmsRouter.route(0, List.of(disabled), "拼多多", body).kind() == SmsRouter.Kind.NONE, "disabled ignored");
        check(SmsRouter.route(0, List.of(slot1), "拼多多", body).kind() == SmsRouter.Kind.NONE, "wrong slot ignored");
    }

    private static void survivesInvalidPatternAndNullSender() {
        OtpProfile invalid = profile("bad", 0, "[", "验证码");
        OtpProfile normal = profile("ok", 0, "拼多多", "验证码");
        String body = "【拼多多】验证码 609992";

        check(SmsRouter.route(0, List.of(invalid), "拼多多", body).kind() == SmsRouter.Kind.NONE, "invalid regex should not crash");
        check(SmsRouter.route(0, List.of(normal), null, body).kind() == SmsRouter.Kind.NONE, "null sender should not crash");
        check(SmsRouter.route(0, List.of(normal), "拼多多", null).kind() == SmsRouter.Kind.NONE, "null body should not crash");
    }

    private static void migratesLegacyProfileOnce() {
        OtpProfile existing = profile("p1", 0, "拼多多", "验证码");
        List<OtpProfile> first = ProfileMutations.withLegacyProfile(
                List.of(existing), "+8613900000000", "ch-legacy", "queue-legacy", "旧队列", "京东", "动态码", 1,
                "http://server-a", "device-a");
        check(first.size() == 2, "legacy profile should be added once");
        OtpProfile added = first.get(1);
        check("ch-legacy".equals(added.channelId()), "legacy channelId preserved");
        check(added.slot() == 1, "legacy slot preserved");
        check("+8613900000000".equals(added.phoneNumber()), "legacy phone preserved");
        check("http://server-a".equals(added.serverUrl()), "legacy profile inherits current server");
        check("device-a".equals(added.deviceId()), "legacy profile inherits current device");

        List<OtpProfile> second = ProfileMutations.withLegacyProfile(
                first, "+8613900000000", "ch-legacy", "queue-legacy", "旧队列", "京东", "动态码", 1,
                "http://server-a", "device-a");
        check(second.size() == 2, "legacy migration must be idempotent");
        check(ProfileMutations.withLegacyProfile(
                List.of(), "+8613800138000", "", "queue", "q", "拼多多", "验证码", 0,
                "http://server-a", "device-a").isEmpty(),
                "blank channelId must not be fabricated");
    }

    private static void upsertsProfileByStableId() {
        OtpProfile first = profile("p1", 0, "拼多多", "验证码");
        OtpProfile updated = new OtpProfile("p1", 0, "+8613800138000", "queue-p1", "队列p1", "京东", "动态码", "ch-p1", true, 2, "http://server-a", "device-a");
        List<OtpProfile> replaced = ProfileMutations.upsert(List.of(first), updated);
        check(replaced.size() == 1, "upsert must replace the same profileId");
        check("京东".equals(replaced.get(0).senderPattern()), "upsert must keep edited values");
        check(ProfileMutations.upsert(replaced, profile("p2", 1, "拼多多", "验证码")).size() == 2, "upsert must append new profiles");
    }

    private static void detectsStaleProfileOwnership() {
        OtpProfile current = new OtpProfile("p1", 0, "+8613800138000", "queue-p1", "队列p1", "拼多多", "验证码", "ch-p1", true, 1, "http://server-a", "device-a");
        OtpProfile otherDevice = new OtpProfile("p2", 0, "+8613800138000", "queue-p2", "队列p2", "拼多多", "验证码", "ch-p2", true, 1, "http://server-a", "device-b");
        OtpProfile otherServer = new OtpProfile("p3", 0, "+8613800138000", "queue-p3", "队列p3", "拼多多", "验证码", "ch-p3", true, 1, "http://server-b", "device-a");
        OtpProfile unknown = new OtpProfile("p4", 0, "+8613800138000", "queue-p4", "队列p4", "拼多多", "验证码", "ch-p4", true, 1, "", "");

        check(!ProfileMutations.needsRebind(current, "http://server-a/", "device-a"), "trailing slash is the same binding");
        check(ProfileMutations.needsRebind(otherDevice, "http://server-a", "device-a"), "other device needs rebind");
        check(ProfileMutations.needsRebind(otherServer, "http://server-a", "device-a"), "other server needs rebind");
        check(!ProfileMutations.needsRebind(unknown, "http://server-a", "device-a"), "unknown ownership stays usable");

        ProfileMutations.ProfileCheck ownership = ProfileMutations.checkOwnership(
                List.of(current, otherDevice, otherServer, unknown), "http://server-a", "device-a");
        check(ownership.usable().size() == 2, "only current-binding profiles stay routable");
        check(ownership.stale().size() == 2, "stale profiles are reported for rebind");

        String body = "【拼多多】验证码 609992";
        check(SmsRouter.route(0, List.of(current), "拼多多", body).kind() == SmsRouter.Kind.SINGLE, "usable profiles still route");
        check(ownership.usable().contains(current), "current profile stays in the routing input");
        check(!ownership.usable().contains(otherDevice), "other-device profile is excluded from routing input");
        check(!ownership.usable().contains(otherServer), "other-server profile is excluded from routing input");
        check(ownership.stale().contains(otherDevice) && ownership.stale().contains(otherServer), "stale profiles are exposed for rebind");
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
