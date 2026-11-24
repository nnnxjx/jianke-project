package com.company.rpa.otp;

import android.content.SharedPreferences;
import org.json.JSONArray;
import org.json.JSONObject;

import java.util.ArrayList;
import java.util.List;
import java.util.UUID;

/**
 * Loads, migrates and persists the multi-rule profile list in SharedPreferences.
 *
 * Migration (D08 / 4.2): legacy channel_profiles entries are kept as-is and
 * the old single-channel preferences become one profile with their original
 * channelId. Migration is idempotent and never fabricates a channelId.
 */
final class ProfileStore {
    static final String KEY_PROFILES = "channel_profiles";
    static final String KEY_MIGRATED = "channel_profiles_migrated";
    static final String KEY_CONFIG_ERROR = "profile_config_error";

    private ProfileStore() {}

    static List<OtpProfile> load(SharedPreferences prefs) {
        String raw = prefs.getString(KEY_PROFILES, "[]");
        List<OtpProfile> profiles = parse(raw, prefs.getString("phone", ""));
        // Report damaged entries before migration can grow the list, otherwise a
        // damaged stored entry and an added legacy profile would cancel out.
        String problem = detectProblem(raw, profiles.size());
        if (!prefs.getBoolean(KEY_MIGRATED, false)) {
            profiles = migrateLegacy(prefs, profiles);
            save(prefs, profiles);
            prefs.edit().putBoolean(KEY_MIGRATED, true).apply();
        }
        if (!problem.equals(prefs.getString(KEY_CONFIG_ERROR, ""))) {
            prefs.edit().putString(KEY_CONFIG_ERROR, problem).apply();
        }
        return profiles;
    }

    static void save(SharedPreferences prefs, List<OtpProfile> profiles) {
        prefs.edit().putString(KEY_PROFILES, serialize(profiles)).apply();
    }

    /**
     * Parses every stored profile. A missing slot stays -1 (never guessed as
     * card 1) and legacy entries without a phone fall back to the old single
     * configuration value; both cases are counted and reported in the UI.
     */
    static List<OtpProfile> parse(String json, String fallbackPhone) {
        List<OtpProfile> result = new ArrayList<>();
        try {
            JSONArray array = new JSONArray(json == null || json.isBlank() ? "[]" : json);
            for (int index = 0; index < array.length(); index++) {
                JSONObject item = array.optJSONObject(index);
                if (item == null) continue;
                String phone = item.optString("phone", item.optString("phoneNumber", ""));
                if (phone.isBlank() && fallbackPhone != null) phone = fallbackPhone;
                try {
                    result.add(new OtpProfile(
                            item.optString("profileId", item.optString("channelId", "")),
                            item.has("slot") ? item.optInt("slot", -1) : -1,
                            phone,
                            item.optString("queueId", ""),
                            item.optString("queueName", ""),
                            item.optString("senderPattern", ".*"),
                            item.optString("keywords", ""),
                            item.optString("channelId", ""),
                            item.optBoolean("enabled", true),
                            item.optInt("configVersion", 1),
                            item.optString("serverUrl", ""),
                            item.optString("deviceId", "")
                    ));
                } catch (IllegalArgumentException ignored) {
                    // Counted by detectProblem and surfaced in the rules card.
                }
            }
        } catch (Exception ignored) {
            // Corrupted JSON is reported by detectProblem.
        }
        return result;
    }

    private static String detectProblem(String raw, int parsedCount) {
        try {
            int total = new JSONArray(raw == null || raw.isBlank() ? "[]" : raw).length();
            if (total <= parsedCount) return "";
            return "有 " + (total - parsedCount) + " 条规则配置损坏已跳过，请重新添加";
        } catch (Exception error) {
            return "规则配置已损坏，已跳过全部规则，请重新添加";
        }
    }

    static String serialize(List<OtpProfile> profiles) {
        JSONArray array = new JSONArray();
        for (OtpProfile profile : profiles) {
            try {
                array.put(new JSONObject()
                        .put("profileId", profile.profileId())
                        .put("slot", profile.slot())
                        .put("phone", profile.phoneNumber())
                        .put("queueId", profile.queueId())
                        .put("queueName", profile.queueName())
                        .put("senderPattern", profile.senderPattern())
                        .put("keywords", profile.keywords())
                        .put("channelId", profile.channelId())
                        .put("enabled", profile.enabled())
                        .put("configVersion", profile.configVersion())
                        .put("serverUrl", profile.serverUrl())
                        .put("deviceId", profile.deviceId()));
            } catch (Exception ignored) {
                // A single unserializable profile must not drop the whole list.
            }
        }
        return array.toString();
    }

    private static List<OtpProfile> migrateLegacy(SharedPreferences prefs, List<OtpProfile> existing) {
        return ProfileMutations.withLegacyProfile(
                existing,
                prefs.getString("phone", ""),
                prefs.getString("channel_id", ""),
                prefs.getString("queue_id", ""),
                prefs.getString("queue_name", ""),
                prefs.getString("sender_pattern", ".*"),
                prefs.getString("keywords", "验证码"),
                prefs.getInt("sim_slot", 0),
                EndpointPreferences.loadAndMigrate(prefs),
                prefs.getString("device_id", ""));
    }

    static OtpProfile upsert(SharedPreferences prefs, OtpProfile profile) {
        save(prefs, ProfileMutations.upsert(load(prefs), profile));
        return profile;
    }

    static boolean remove(SharedPreferences prefs, String profileId) {
        List<OtpProfile> profiles = new ArrayList<>(load(prefs));
        boolean removed = profiles.removeIf(profile -> profile.profileId().equals(profileId));
        if (removed) save(prefs, profiles);
        return removed;
    }

    static boolean setEnabled(SharedPreferences prefs, String profileId, boolean enabled) {
        List<OtpProfile> profiles = new ArrayList<>(load(prefs));
        for (int index = 0; index < profiles.size(); index++) {
            OtpProfile profile = profiles.get(index);
            if (profile.profileId().equals(profileId)) {
                profiles.set(index, new OtpProfile(profile.profileId(), profile.slot(), profile.phoneNumber(), profile.queueId(), profile.queueName(), profile.senderPattern(), profile.keywords(), profile.channelId(), enabled, profile.configVersion() + 1, profile.serverUrl(), profile.deviceId()));
                save(prefs, profiles);
                return true;
            }
        }
        return false;
    }

    static String newProfileId() {
        return "profile-" + UUID.randomUUID().toString().replace("-", "");
    }
}
