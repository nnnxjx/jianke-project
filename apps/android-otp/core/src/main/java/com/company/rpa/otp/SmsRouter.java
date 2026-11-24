package com.company.rpa.otp;

import java.util.ArrayList;
import java.util.Collections;
import java.util.List;
import java.util.regex.Pattern;
import java.util.regex.PatternSyntaxException;

/**
 * Pure SMS routing decision, safe to unit-test on a JVM without Android.
 *
 * Rules for the current phase (D05/D06):
 *  - Only enabled profiles of the receiving SIM slot are considered.
 *  - Zero matches -> ignored; one match -> report to that channel;
 *    multiple matches -> conflict, do not report and do not fan out.
 */
public final class SmsRouter {
    public enum Kind { NONE, SINGLE, CONFLICT }

    public record RouteResult(Kind kind, List<OtpProfile> matched, String reason) {
        public RouteResult {
            matched = matched == null ? Collections.emptyList() : Collections.unmodifiableList(new ArrayList<>(matched));
            reason = reason == null ? "" : reason;
        }

        public static RouteResult none(String reason) { return new RouteResult(Kind.NONE, Collections.emptyList(), reason); }
        public static RouteResult single(OtpProfile profile) { return new RouteResult(Kind.SINGLE, List.of(profile), ""); }
        public static RouteResult conflict(List<OtpProfile> profiles) { return new RouteResult(Kind.CONFLICT, profiles, "MULTIPLE_RULES_MATCHED"); }

        public OtpProfile only() {
            return kind == Kind.SINGLE ? matched.get(0) : null;
        }
    }

    private SmsRouter() {}

    public static RouteResult route(int slot, List<OtpProfile> profiles, String sender, String body) {
        if (profiles == null || profiles.isEmpty()) return RouteResult.none("NO_ENABLED_RULES");
        String safeSender = sender == null ? "" : sender;
        String safeBody = body == null ? "" : body;
        List<OtpProfile> matched = new ArrayList<>();
        List<String> errors = new ArrayList<>();
        for (OtpProfile profile : profiles) {
            if (profile == null || !profile.enabled() || profile.slot() != slot) continue;
            if (!profile.isReady()) {
                errors.add(profile.profileId() + ":NOT_READY");
                continue;
            }
            try {
                if (matches(profile, safeSender, safeBody)) matched.add(profile);
            } catch (PatternSyntaxException error) {
                // An invalid stored regex must not crash the broadcast receiver.
                errors.add(profile.profileId() + ":INVALID_PATTERN");
            }
        }
        if (matched.isEmpty()) {
            return RouteResult.none(errors.isEmpty() ? "NO_MATCH" : String.join(",", errors));
        }
        if (matched.size() == 1) return RouteResult.single(matched.get(0));
        return RouteResult.conflict(matched);
    }

    private static boolean matches(OtpProfile profile, String sender, String body) {
        if (!Pattern.compile(profile.senderPattern(), Pattern.CASE_INSENSITIVE).matcher(sender).find()) return false;
        List<String> keywords = profile.keywordList();
        if (keywords.isEmpty()) return false;
        for (String keyword : keywords) {
            if (!body.contains(keyword)) return false;
        }
        return true;
    }
}
