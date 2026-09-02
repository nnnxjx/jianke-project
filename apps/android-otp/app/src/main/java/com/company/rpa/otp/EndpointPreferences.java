package com.company.rpa.otp;

import android.content.SharedPreferences;

import java.net.URI;

final class EndpointPreferences {
    static final String DEFAULT_SERVER_URL = "http://rpa-platform-api.dev.jianke.com";
    private static final String SERVER_URL_KEY = "server_url";

    private EndpointPreferences() {}

    static String loadAndMigrate(SharedPreferences prefs) {
        String serverUrl = prefs.getString(SERVER_URL_KEY, "").trim();
        if (serverUrl.isBlank()) {
            serverUrl = legacyServerUrl(prefs);
        }
        if (serverUrl.isBlank()) {
            serverUrl = DEFAULT_SERVER_URL;
        }
        serverUrl = new ConnectionConfig(serverUrl, "binding", "验证码").serverUrl();
        save(prefs, serverUrl);
        return serverUrl;
    }

    static void save(SharedPreferences prefs, String serverUrl) {
        prefs.edit()
                .putString(SERVER_URL_KEY, serverUrl)
                .remove("host")
                .remove("port")
                .apply();
    }

    private static String legacyServerUrl(SharedPreferences prefs) {
        String host = prefs.getString("host", "").trim();
        if (host.isBlank()) return "";
        String value = host.matches("(?i)^https?://.*") ? host : "http://" + host;
        try {
            URI uri = URI.create(value);
            if (uri.getPort() < 0) value = value.replaceAll("/+$", "") + ":" + prefs.getInt("port", 8000);
        } catch (Exception ignored) {
            return "";
        }
        return value;
    }
}
