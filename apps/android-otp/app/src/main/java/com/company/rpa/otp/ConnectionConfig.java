package com.company.rpa.otp;

import java.net.URI;
import java.util.Arrays;
import java.util.List;
import java.util.stream.Collectors;

public record ConnectionConfig(String serverUrl, String queueName, String keywords) {
    public ConnectionConfig {
        serverUrl = normalizeServerUrl(serverUrl);
        queueName = queueName == null ? "" : queueName.trim();
        keywords = keywords == null ? "" : keywords.trim();
        if (queueName.isBlank()) throw new IllegalArgumentException("queueName is required");
    }

    public String baseUrl() {
        return serverUrl;
    }

    public List<String> keywordList() {
        return Arrays.stream(keywords.split("[,，\\n]"))
                .map(String::trim)
                .filter(value -> !value.isBlank())
                .collect(Collectors.toList());
    }

    public boolean isReady() { return !keywordList().isEmpty(); }

    private static String normalizeServerUrl(String source) {
        String value = source == null ? "" : source.trim().replaceAll("/+$", "");
        try {
            URI uri = URI.create(value);
            String scheme = uri.getScheme();
            if (scheme == null || !(scheme.equalsIgnoreCase("http") || scheme.equalsIgnoreCase("https")) || uri.getHost() == null) {
                throw new IllegalArgumentException();
            }
            if (uri.getPort() > 65535 || uri.getRawQuery() != null || uri.getRawFragment() != null) {
                throw new IllegalArgumentException();
            }
            return value;
        } catch (Exception error) {
            throw new IllegalArgumentException("服务 URL 必须是完整的 http:// 或 https:// 地址");
        }
    }
}
