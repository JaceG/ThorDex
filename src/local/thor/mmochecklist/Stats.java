package local.thor.mmochecklist;

import android.app.AlertDialog;
import android.os.Build;

import java.io.File;
import java.io.FileInputStream;
import java.io.FileOutputStream;
import java.io.PrintWriter;
import java.io.StringWriter;
import java.net.HttpURLConnection;
import java.net.URL;
import java.net.URLEncoder;
import java.nio.charset.StandardCharsets;
import java.util.UUID;

/**
 * Anonymous usage counts, off until the person says yes. At most once a day the app calls the report endpoint with
 * the counts in its link (a random id, app version, device model, Android version, guides opened since the last
 * report, and the last crash). tools/stats_lambda.py keeps one row per device per day, without the caller's address;
 * tools/stats.py prints the totals. Turning it off deletes the id and anything not yet sent.
 */
public final class Stats {
    public static final String PING = "https://dl.getthordex.com/ping"; // ThorDex CloudFront, forwards to the stats Lambda
    static final long DAY = 24 * 60 * 60 * 1000L;
    static final String ABOUT = "ThorDex can send a short, anonymous report once a day: the app version, your device model and "
            + "Android version, which guides you opened, and what went wrong if the app crashed.\n\n"
            + "No account, name, location or anything you typed. It uses a random number that isn't tied to you, and turning "
            + "this off in Options deletes it.";

    static File crashFile;

    static boolean on() { return Base.prefs.getString("statsId", null) != null; }

    /** Once per process: a crash is written down (only while on) and sent with the next report. */
    static void watchCrashes(File dir) {
        crashFile = new File(dir, "crash.txt");
        Thread.UncaughtExceptionHandler before = Thread.getDefaultUncaughtExceptionHandler();
        Thread.setDefaultUncaughtExceptionHandler((t, e) -> {
            try {
                if (on()) try (FileOutputStream out = new FileOutputStream(crashFile)) { out.write(crash(e).getBytes(StandardCharsets.UTF_8)); }
            } catch (Throwable ignored) { }
            if (before != null) before.uncaughtException(t, e);
        });
    }

    /** The exception and its first frames, short enough to fit in a link. */
    public static String crash(Throwable e) {
        StringWriter w = new StringWriter();
        e.printStackTrace(new PrintWriter(w));
        String[] lines = w.toString().split("\n");
        StringBuilder out = new StringBuilder();
        for (int i = 0; i < lines.length && i < 8; i++) out.append(lines[i].trim()).append('\n');
        return out.length() > 1200 ? out.substring(0, 1200) : out.toString();
    }

    /** "a:2,b:1" with one more open of id. */
    public static String count(String counts, String id) {
        StringBuilder out = new StringBuilder();
        boolean found = false;
        if (counts != null && !counts.isEmpty()) for (String c : counts.split(",")) {
            int at = c.lastIndexOf(':');
            if (at < 0) continue;
            String key = c.substring(0, at);
            int n = Integer.parseInt(c.substring(at + 1));
            if (key.equals(id)) { n++; found = true; }
            out.append(out.length() == 0 ? "" : ",").append(key).append(':').append(n);
        }
        if (!found) out.append(out.length() == 0 ? "" : ",").append(id).append(":1");
        return out.toString();
    }

    static void opened(String gameId) {
        if (Base.prefs != null && on()) Base.prefs.edit().putString("statsGuides", count(Base.prefs.getString("statsGuides", ""), gameId)).apply();
    }

    /** The report's link. Every value is encoded, so nothing in it can break the query. */
    /** "AYN Thor": the maker only when the model doesn't already start with it (the Thor's MODEL is "AYN Thor"). */
    public static String model(String maker, String model) {
        return model.toLowerCase(java.util.Locale.ROOT).startsWith(maker.toLowerCase(java.util.Locale.ROOT)) ? model : maker + " " + model;
    }

    public static String link(String id, String version, String model, int sdk, String guides, String crash) {
        String q = PING + "?id=" + enc(id) + "&v=" + enc(version) + "&m=" + enc(model) + "&a=" + sdk + "&g=" + enc(guides == null ? "" : guides);
        return crash == null || crash.isEmpty() ? q : q + "&c=" + enc(crash);
    }

    static String enc(String s) {
        try { return URLEncoder.encode(s, "UTF-8"); } catch (java.io.UnsupportedEncodingException e) { throw new RuntimeException(e); }
    }

    /** On launch: once a day while on. Counts are cleared only after the server answered. */
    static void send(Base a) {
        if (!on() || System.currentTimeMillis() - Base.prefs.getLong("statsSent", 0) < DAY) return;
        String guides = Base.prefs.getString("statsGuides", "");
        String crash = null;
        try (FileInputStream in = new FileInputStream(crashFile)) { crash = Updater.read(in); } catch (Exception ignored) { }
        String url = link(Base.prefs.getString("statsId", ""), Updater.installedName(a), model(Build.MANUFACTURER, Build.MODEL), Build.VERSION.SDK_INT, guides, crash);
        new Thread(() -> {
            try {
                HttpURLConnection c = (HttpURLConnection) new URL(url).openConnection();
                c.setConnectTimeout(10000);
                c.setReadTimeout(15000);
                c.setRequestProperty("User-Agent", "ThorDex-stats");
                int code = c.getResponseCode();
                c.disconnect();
                if (code >= 500) return;
                a.runOnUiThread(() -> {
                    if (!on()) return; // turned off while this was sending
                    String now = Base.prefs.getString("statsGuides", "");
                    Base.prefs.edit().putLong("statsSent", System.currentTimeMillis())
                            .putString("statsGuides", now.equals(guides) ? "" : now).apply(); // shortcut: opens counted mid-send are sent twice, fine for counts
                    crashFile.delete();
                });
            } catch (Exception ignored) { } // offline: try again next launch
        }).start();
    }

    static void set(Base a, boolean yes) {
        if (yes == on()) return;
        if (yes) {
            Base.prefs.edit().putString("statsId", UUID.randomUUID().toString()).putString("statsGuides", Base.game.id + ":1").putLong("statsSent", 0).apply();
            send(a);
        } else {
            Base.prefs.edit().remove("statsId").remove("statsGuides").remove("statsSent").apply();
            crashFile.delete();
        }
    }

    /** The question, from the launch sequence (once, not on the very first run) or from Options. */
    static void ask(Base a, Runnable then) {
        new AlertDialog.Builder(a)
                .setTitle("Help improve ThorDex?")
                .setMessage(ABOUT)
                .setPositiveButton("Share", (d, w) -> set(a, true))
                .setNegativeButton(on() ? "Turn off" : "No thanks", (d, w) -> set(a, false))
                .setOnDismissListener(d -> then.run())
                .show();
    }

    static void askOnce(MainActivity a, boolean firstRun, Runnable then) {
        if (firstRun || Base.prefs.getBoolean("statsAsked", false)) { then.run(); return; }
        Base.prefs.edit().putBoolean("statsAsked", true).apply(); // backing out of the question counts as no
        ask(a, then);
    }
}
