package dev.castremote;

import org.json.JSONArray;
import org.json.JSONObject;

import java.io.ByteArrayOutputStream;
import java.io.InputStream;
import java.net.HttpURLConnection;
import java.net.URL;
import java.nio.charset.StandardCharsets;

/** Looks for a newer APK in the GitHub repo's latest release. */
final class UpdateChecker {
    static final class Update {
        final String version;
        final String apkUrl;
        final String pageUrl;
        final String notes;

        Update(String version, String apkUrl, String pageUrl, String notes) {
            this.version = version;
            this.apkUrl = apkUrl;
            this.pageUrl = pageUrl;
            this.notes = notes;
        }
    }

    /** Returns the newer release, or null if this build is current. Runs network I/O: call off the main thread. */
    static Update check(String repo, String currentVersion) throws Exception {
        if (repo == null || repo.isEmpty()) return null;
        HttpURLConnection c = (HttpURLConnection) new URL("https://api.github.com/repos/" + repo + "/releases/latest").openConnection();
        c.setRequestProperty("Accept", "application/vnd.github+json");
        c.setConnectTimeout(8000);
        c.setReadTimeout(8000);
        try {
            if (c.getResponseCode() == 404) return null;  // no releases yet
            if (c.getResponseCode() != 200) throw new IllegalStateException("GitHub returned " + c.getResponseCode());
            JSONObject r = new JSONObject(read(c.getInputStream()));
            String version = r.getString("tag_name").replaceFirst("^[vV]", "");
            if (compare(version, currentVersion) <= 0) return null;
            String apk = null;
            JSONArray assets = r.optJSONArray("assets");
            for (int i = 0; assets != null && i < assets.length(); i++) {
                JSONObject a = assets.getJSONObject(i);
                if (a.getString("name").endsWith(".apk")) {
                    apk = a.getString("browser_download_url");
                    break;
                }
            }
            return new Update(version, apk, r.optString("html_url"), r.optString("body", ""));
        } finally {
            c.disconnect();
        }
    }

    static int compare(String a, String b) {
        String[] x = a.split("[.\\-]"), y = b.split("[.\\-]");
        for (int i = 0; i < Math.max(x.length, y.length); i++) {
            int p = i < x.length ? num(x[i]) : 0, q = i < y.length ? num(y[i]) : 0;
            if (p != q) return Integer.compare(p, q);
        }
        return 0;
    }

    private static int num(String s) {
        try { return Integer.parseInt(s.replaceAll("\\D", "")); } catch (Exception e) { return 0; }
    }

    private static String read(InputStream in) throws Exception {
        ByteArrayOutputStream b = new ByteArrayOutputStream();
        byte[] buf = new byte[8192];
        int n;
        while ((n = in.read(buf)) > 0) b.write(buf, 0, n);
        return b.toString(StandardCharsets.UTF_8.name());
    }
}
