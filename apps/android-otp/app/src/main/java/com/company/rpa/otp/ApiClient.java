package com.company.rpa.otp;

import org.json.JSONArray;
import org.json.JSONObject;

import java.io.BufferedReader;
import java.io.IOException;
import java.io.InputStream;
import java.io.InputStreamReader;
import java.io.OutputStream;
import java.net.HttpURLConnection;
import java.net.URL;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.List;

public final class ApiClient {
    public record BindResult(String deviceId, String deviceToken) {}
    public record QueueOption(String queueId, String queueName) {
        @Override public String toString() { return queueName + " (" + queueId + ")"; }
    }
    public record ChannelOption(String channelId, String phoneNumber, String queueId, String queueName,
                                String senderPattern, String keywords, String codeRegex, int ttlSeconds,
                                String matchMode) {}

    /** Stable API failure carrying the server error code for mapping. */
    public static final class ApiException extends IOException {
        private final String code;
        private final int status;

        public ApiException(String code, int status) {
            super(code);
            this.code = code;
            this.status = status;
        }

        public String code() { return code; }
        public int status() { return status; }
    }

    private final String baseUrl;

    public ApiClient(String baseUrl) {
        this.baseUrl = baseUrl.replaceAll("/+$", "");
    }

    public BindResult bind(String accessKey, String secretKey, String deviceName) throws Exception {
        JSONObject body = new JSONObject()
                .put("accessKey", accessKey)
                .put("secretKey", secretKey)
                .put("deviceName", deviceName);
        JSONObject response = request("POST", "/api/v1/otp/devices/bind", null, body);
        return new BindResult(response.getString("deviceId"), response.getString("deviceToken"));
    }

    public List<QueueOption> listQueues(String deviceToken) throws Exception {
        JSONObject response = request("GET", "/api/v1/otp/device/queues", deviceToken, null);
        JSONArray items = response.getJSONArray("items");
        List<QueueOption> queues = new ArrayList<>();
        for (int index = 0; index < items.length(); index++) {
            JSONObject item = items.getJSONObject(index);
            queues.add(new QueueOption(item.getString("queueId"), item.getString("queueName")));
        }
        return queues;
    }

    public String createChannel(
            String deviceToken,
            String phoneNumber,
            String queueId,
            String senderPattern,
            List<String> keywords
    ) throws Exception {
        return createChannel(deviceToken, phoneNumber, queueId, senderPattern, keywords, null);
    }

    public String createChannel(
            String deviceToken,
            String phoneNumber,
            String queueId,
            String senderPattern,
            List<String> keywords,
            String codeRegex
    ) throws Exception {
        JSONArray keywordPatterns = new JSONArray();
        for (String keyword : keywords) keywordPatterns.put(keyword);
        JSONObject body = new JSONObject()
                .put("phoneNumber", phoneNumber)
                .put("queueId", queueId)
                .put("senderPattern", senderPattern)
                .put("keywordPatterns", keywordPatterns)
                .put("ttlSeconds", 600);
        if (codeRegex != null && !codeRegex.isBlank()) body.put("codeRegex", codeRegex);
        return request("POST", "/api/v1/otp/device/channels", deviceToken, body).getString("channelId");
    }

    public List<ChannelOption> listChannels(String deviceToken) throws Exception {
        JSONObject response = request("GET", "/api/v1/otp/device/channels", deviceToken, null);
        JSONArray items = response.optJSONArray("items");
        List<ChannelOption> channels = new ArrayList<>();
        if (items == null) return channels;
        for (int index = 0; index < items.length(); index++) {
            JSONObject item = items.optJSONObject(index);
            if (item == null) continue;
            channels.add(new ChannelOption(
                    item.optString("channelId", ""),
                    item.optString("phoneNumber", ""),
                    item.optString("queueId", ""),
                    item.optString("queueName", ""),
                    item.optString("senderPattern", ""),
                    String.join(",", jsonToList(item.optJSONArray("keywordPatterns"))),
                    item.optString("codeRegex", ""),
                    item.optInt("ttlSeconds", 600),
                    item.optString("matchMode", "CHANNEL_SERIAL")
            ));
        }
        return channels;
    }

    /**
     * PATCH only the fields the App edits. Omitted fields keep their stored
     * value, so editing a rule never clears codeRegex or resets the TTL.
     */
    public void updateChannel(String deviceToken, String channelId, String senderPattern, List<String> keywords) throws Exception {
        JSONArray keywordPatterns = new JSONArray();
        for (String keyword : keywords) keywordPatterns.put(keyword);
        JSONObject body = new JSONObject()
                .put("senderPattern", senderPattern)
                .put("keywordPatterns", keywordPatterns);
        request("PATCH", "/api/v1/otp/device/channels/" + channelId, deviceToken, body);
    }

    public void retireChannel(String deviceToken, String channelId) throws Exception {
        request("POST", "/api/v1/otp/device/channels/" + channelId + "/retire", deviceToken, null);
    }

    private static List<String> jsonToList(JSONArray array) {
        List<String> values = new ArrayList<>();
        if (array == null) return values;
        for (int index = 0; index < array.length(); index++) values.add(String.valueOf(array.opt(index)));
        return values;
    }

    public void uploadMessage(
            String deviceToken,
            String idempotencyKey,
            String channelId,
            String sender,
            String bodyText
    ) throws Exception {
        JSONObject body = new JSONObject()
                .put("idempotencyKey", idempotencyKey)
                .put("channelId", channelId)
                .put("sender", sender)
                .put("body", bodyText);
        request("POST", "/api/v1/otp/device/messages", deviceToken, body);
    }

    private JSONObject request(String method, String path, String token, JSONObject body) throws Exception {
        HttpURLConnection connection = (HttpURLConnection) new URL(baseUrl + path).openConnection();
        try {
            connection.setRequestMethod(method);
            connection.setConnectTimeout(5000);
            connection.setReadTimeout(8000);
            connection.setRequestProperty("Accept", "application/json");
            if (token != null && !token.isBlank()) connection.setRequestProperty("Authorization", "Bearer " + token);
            if (body != null) {
                connection.setDoOutput(true);
                connection.setRequestProperty("Content-Type", "application/json; charset=utf-8");
                try (OutputStream output = connection.getOutputStream()) {
                    output.write(body.toString().getBytes(StandardCharsets.UTF_8));
                }
            }
            int status = connection.getResponseCode();
            String responseBody = read(status >= 400 ? connection.getErrorStream() : connection.getInputStream());
            if (status < 200 || status >= 300) {
                String code = "";
                try { code = new JSONObject(responseBody).optString("code", ""); }
                catch (Exception ignored) {}
                if (code.isBlank()) code = "HTTP_" + status;
                throw new ApiException(code, status);
            }
            return responseBody.isBlank() ? new JSONObject() : new JSONObject(responseBody);
        } finally {
            connection.disconnect();
        }
    }

    private static String read(InputStream stream) throws IOException {
        if (stream == null) return "";
        StringBuilder content = new StringBuilder();
        try (BufferedReader reader = new BufferedReader(new InputStreamReader(stream, StandardCharsets.UTF_8))) {
            String line;
            while ((line = reader.readLine()) != null) content.append(line);
        }
        return content.toString();
    }
}
