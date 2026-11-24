package com.company.rpa.otp;

import java.util.ArrayList;
import java.util.List;

/** Pure profile list mutations, safe to unit-test on a JVM without Android. */
public final class ProfileMutations {
    private ProfileMutations() {}

    /**
     * Adds the legacy single configuration as one profile when it is valid and
     * not already present. Repeated runs are no-ops, so migration is idempotent.
     */
    public static List<OtpProfile> withLegacyProfile(
            List<OtpProfile> existing,
            String phone,
            String channelId,
            String queueId,
            String queueName,
            String senderPattern,
            String keywords,
            int slot,
            String serverUrl,
            String deviceId) {
        List<OtpProfile> result = new ArrayList<>();
        if (existing != null) result.addAll(existing);
        if (phone == null || channelId == null || queueId == null) return result;
        if (!phone.matches("\\+[1-9]\\d{7,14}") || channelId.isBlank() || queueId.isBlank()) return result;
        for (OtpProfile profile : result) {
            if (channelId.equals(profile.channelId())) return result;
        }
        try {
            result.add(new OtpProfile(
                    channelId,
                    slot,
                    phone,
                    queueId,
                    queueName == null ? "" : queueName,
                    senderPattern == null || senderPattern.isBlank() ? ".*" : senderPattern,
                    keywords == null || keywords.isBlank() ? "验证码" : keywords,
                    channelId,
                    true,
                    1,
                    serverUrl,
                    deviceId));
        } catch (IllegalArgumentException ignored) {
            // Invalid legacy values must not fabricate a profile.
        }
        return result;
    }

    /** Result of splitting profiles by whether they still belong to the current binding. */
    public record ProfileCheck(List<OtpProfile> usable, List<OtpProfile> stale) {
        public ProfileCheck {
            usable = usable == null ? List.of() : List.copyOf(usable);
            stale = stale == null ? List.of() : List.copyOf(stale);
        }
    }

    /**
     * A profile is stale when it was saved against another service URL or device
     * identity: its channelId is owned by the old service/device and uploading
     * would fail with DEVICE_CHANNEL_FORBIDDEN. Profiles without ownership data
     * (migrated from older App versions) are treated as usable.
     */
    public static boolean needsRebind(OtpProfile profile, String currentServerUrl, String currentDeviceId) {
        if (profile == null) return false;
        String savedServer = normalizeUrl(profile.serverUrl());
        if (!savedServer.isEmpty() && !savedServer.equals(normalizeUrl(currentServerUrl))) return true;
        String savedDevice = profile.deviceId() == null ? "" : profile.deviceId().trim();
        String device = currentDeviceId == null ? "" : currentDeviceId.trim();
        return !savedDevice.isEmpty() && !savedDevice.equals(device);
    }

    /** Splits stored profiles so routing never uploads through an old identity. */
    public static ProfileCheck checkOwnership(List<OtpProfile> profiles, String currentServerUrl, String currentDeviceId) {
        List<OtpProfile> usable = new ArrayList<>();
        List<OtpProfile> stale = new ArrayList<>();
        if (profiles != null) {
            for (OtpProfile profile : profiles) {
                if (profile == null) continue;
                if (needsRebind(profile, currentServerUrl, currentDeviceId)) stale.add(profile);
                else usable.add(profile);
            }
        }
        return new ProfileCheck(usable, stale);
    }

    private static String normalizeUrl(String value) {
        if (value == null) return "";
        return value.trim().replaceAll("/+$", "");
    }

    /** Replaces by stable profileId, otherwise appends (used by rule saving). */
    public static List<OtpProfile> upsert(List<OtpProfile> profiles, OtpProfile profile) {
        List<OtpProfile> result = new ArrayList<>();
        if (profiles != null) result.addAll(profiles);
        for (int index = 0; index < result.size(); index++) {
            if (result.get(index).profileId().equals(profile.profileId())) {
                result.set(index, profile);
                return result;
            }
        }
        result.add(profile);
        return result;
    }
}
