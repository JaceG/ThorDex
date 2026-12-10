package local.thor.mmochecklist;

import android.app.AlertDialog;
import android.app.PendingIntent;
import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;
import android.content.IntentFilter;
import android.content.pm.PackageInfo;
import android.content.pm.PackageInstaller;
import android.net.Uri;
import android.os.Build;
import android.provider.Settings;
import android.widget.LinearLayout;
import android.widget.ProgressBar;
import android.widget.TextView;

import org.json.JSONArray;
import org.json.JSONObject;

import java.io.ByteArrayOutputStream;
import java.io.File;
import java.io.FileInputStream;
import java.io.FileOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.HttpURLConnection;
import java.net.URL;

/**
 * Keeps the app up to date from dl.getthordex.com. latest.json there has the shape of GitHub's releases/latest
 * answer (tag_name, body, assets[] with name, browser_download_url and size), which older versions read. When the app opens (at most every 6 hours) it reads the latest
 * release; if that is newer than what's installed it offers it, downloads the release's APK and hands it to Android,
 * which asks the person to confirm. Android only installs it over this app if it's signed with the same key.
 * On Android 12 and later, once the person has allowed installs from ThorDex, an update the app finds by itself is
 * downloaded quietly and installed when both windows are out of sight, with no confirm screen (an app may update
 * itself without one: PackageInstaller.SessionParams.setRequireUserAction). If that fails or Android asks anyway,
 * the version is offered the usual way next time the app opens.
 */
public final class Updater {
    static final String FEED = "https://dl.getthordex.com/latest.json";
    static final String INSTALLED = "local.thor.mmochecklist.UPDATE_RESULT";
    static final long EVERY = 6 * 60 * 60 * 1000L;

    static final class Release { String tag, notes, url; long size; int code; }

    final Base a;
    boolean busy;
    Release waiting; // offered, waiting for the person to allow installs from this app
    File ready; // downloaded quietly, installed once the app is out of sight
    static boolean listening;

    Updater(Base a) { this.a = a; }

    /** v1.2.3 or 1.2.3 as a number that grows with the version (10203); -1 if the tag isn't a version. */
    public static int code(String tag) {
        String[] p = tag.trim().replaceFirst("^[vV]", "").split("\\.");
        if (p.length != 3) return -1;
        try {
            int x = Integer.parseInt(p[0]), y = Integer.parseInt(p[1]), z = Integer.parseInt(p[2]);
            return x < 0 || y < 0 || y > 99 || z < 0 || z > 99 ? -1 : x * 10000 + y * 100 + z;
        } catch (NumberFormatException e) {
            return -1;
        }
    }

    /**
     * For testing on the device: launching the app with --es updateFeed http://127.0.0.1:PORT/latest.json reads
     * releases from a local server instead of GitHub (an empty value goes back to the real feed). Only this device's own
     * address is accepted; whatever it serves still has to be signed with this app's key to install.
     */
    void takeTestFeed(Intent i) {
        String feed = i == null ? null : i.getStringExtra("updateFeed");
        if (feed == null) return;
        if (feed.isEmpty()) a.prefs.edit().remove("updateFeed").apply();
        else if (feed.startsWith("http://127.0.0.1:") || feed.startsWith("http://localhost:")) a.prefs.edit().putString("updateFeed", feed).putLong("updateChecked", 0).apply();
    }

    int installed() {
        try {
            PackageInfo p = a.getPackageManager().getPackageInfo(a.getPackageName(), 0);
            return (int) (Build.VERSION.SDK_INT >= 28 ? p.getLongVersionCode() : p.versionCode);
        } catch (Exception e) {
            return 0;
        }
    }

    static String installedName(Context c) {
        try { return c.getPackageManager().getPackageInfo(c.getPackageName(), 0).versionName; } catch (Exception e) { return "?"; }
    }

    /** byHand: the person asked, so say so when there's nothing new or the check failed. */
    void check(boolean byHand) { check(byHand, () -> { }); }

    /** then: runs once this check is over and any offer it showed was turned down (not after Update). */
    void check(boolean byHand, Runnable then) {
        long now = System.currentTimeMillis();
        if (busy || (!byHand && now - a.prefs.getLong("updateChecked", 0) < EVERY)) { then.run(); return; }
        busy = true;
        String feed = a.prefs.getString("updateFeed", FEED);
        new Thread(() -> {
            Release found = null;
            String error = null;
            try { found = latest(feed); } catch (Exception e) { error = Packs.why(e); }
            Release r = found;
            String err = error;
            a.runOnUiThread(() -> {
                busy = false;
                if (err == null) a.prefs.edit().putLong("updateChecked", now).apply();
                offer(r, err, byHand, then);
            });
        }).start();
    }

    static Release latest(String feed) throws IOException, org.json.JSONException {
        HttpURLConnection c = (HttpURLConnection) new URL(feed).openConnection();
        c.setConnectTimeout(10000);
        c.setReadTimeout(15000);
        c.setRequestProperty("User-Agent", "ThorDex-updater");
        if (c.getResponseCode() == 404) return null; // no release published yet
        if (c.getResponseCode() != 200) throw new IOException("the update server answered " + c.getResponseCode());
        JSONObject j = new JSONObject(read(c.getInputStream()));
        Release r = new Release();
        r.tag = j.getString("tag_name");
        r.code = code(r.tag);
        r.notes = j.optString("body", "").trim();
        JSONArray assets = j.getJSONArray("assets");
        for (int k = 0; k < assets.length(); k++) {
            JSONObject f = assets.getJSONObject(k);
            if (f.getString("name").endsWith(".apk")) { r.url = f.getString("browser_download_url"); r.size = f.optLong("size", 0); }
        }
        return r.url == null || r.code < 0 ? null : r;
    }

    void offer(Release r, String error, boolean byHand, Runnable then) {
        if (a.isFinishing()) return;
        if (error != null) { if (byHand) a.toast("Couldn't check for updates: " + error); then.run(); return; }
        if (r == null || r.code <= installed()) { if (byHand) a.toast("You have the latest version (" + installedName(a) + ")"); then.run(); return; }
        // one quiet try per version; if anything goes wrong it's offered the usual way next time
        if (!byHand && Build.VERSION.SDK_INT >= 31 && a.getPackageManager().canRequestPackageInstalls() && !r.tag.equals(a.prefs.getString("quietTried", null))) {
            fetchQuietly(r);
            then.run();
            return;
        }
        String notes = (r.notes.length() > 700 ? r.notes.substring(0, 700) + "…" : r.notes).replaceAll("(?m)^- ", "• "); // as What's New lists them
        new AlertDialog.Builder(a)
                .setTitle("Version " + r.tag.replaceFirst("^[vV]", "") + " is available")
                .setMessage((notes.isEmpty() ? "" : notes + "\n\n") + "You have " + installedName(a) + ". Your characters and ticked steps are kept.")
                .setPositiveButton("Update", (d, w) -> install(r))
                .setNegativeButton("Later", (d, w) -> then.run())
                .setOnCancelListener(d -> then.run())
                .show();
    }

    /** Called when the window comes back: carries on once installs from this app have been allowed. */
    void resume() {
        if (waiting != null && a.getPackageManager().canRequestPackageInstalls()) {
            Release r = waiting;
            waiting = null;
            install(r);
        }
    }

    void install(Release r) {
        if (!a.getPackageManager().canRequestPackageInstalls()) {
            waiting = r; // Android asks once whether this app may install updates
            a.toast("Allow installs from ThorDex, then come back");
            a.startActivity(new Intent(Settings.ACTION_MANAGE_UNKNOWN_APP_SOURCES, Uri.parse("package:" + a.getPackageName())));
            return;
        }
        ProgressBar bar = new ProgressBar(a, null, android.R.attr.progressBarStyleHorizontal);
        bar.setMax(1000);
        TextView status = a.label("Downloading…", 15, false, 0);
        LinearLayout box = a.vbox();
        box.setPadding(a.dp(20), a.dp(12), a.dp(20), a.dp(4));
        box.addView(status);
        box.addView(bar);
        AlertDialog progress = new AlertDialog.Builder(a).setTitle("Updating to " + r.tag.replaceFirst("^[vV]", "")).setView(box).setCancelable(false).show();
        File apk = new File(a.getCacheDir(), "update.apk");
        new Thread(() -> {
            String error = null;
            try {
                download(r, apk, done -> a.runOnUiThread(() -> bar.setProgress((int) (done * 1000))));
                PackageInfo p = a.getPackageManager().getPackageArchiveInfo(apk.getPath(), 0);
                if (p == null || !a.getPackageName().equals(p.packageName)) throw new IOException("the download isn't this app");
                commit(apk);
            } catch (Exception e) {
                error = Packs.why(e);
            }
            String err = error;
            a.runOnUiThread(() -> {
                if (a.isDestroyed()) return; // closed meanwhile: its progress box went with it
                progress.dismiss();
                if (err != null) a.toast("Update failed: " + err);
            });
        }).start();
    }

    void fetchQuietly(Release r) {
        busy = true;
        a.prefs.edit().putString("quietTried", r.tag).apply();
        File apk = new File(a.getCacheDir(), "update.apk");
        new Thread(() -> {
            boolean ok;
            try {
                download(r, apk, done -> { });
                PackageInfo p = a.getPackageManager().getPackageArchiveInfo(apk.getPath(), 0);
                ok = p != null && a.getPackageName().equals(p.packageName);
            } catch (Exception e) {
                ok = false; // tried again at the next check
            }
            boolean got = ok;
            a.runOnUiThread(() -> {
                busy = false;
                if (!got) { a.prefs.edit().putLong("updateChecked", 0).apply(); return; }
                ready = apk;
                if (Base.shown == 0) whenAway();
            });
        }).start();
    }

    /** Both windows are out of sight: installing now closes nothing the person is looking at. */
    void whenAway() {
        File apk = ready;
        if (apk == null) return;
        ready = null;
        new Thread(() -> {
            try { commit(apk); } catch (Exception e) { a.prefs.edit().putLong("updateChecked", 0).apply(); }
        }).start();
    }

    interface Progress { void at(double done); }

    static void download(Release r, File to, Progress progress) throws IOException {
        HttpURLConnection c = (HttpURLConnection) new URL(r.url).openConnection(); // a redirect from https to https is followed
        c.setConnectTimeout(10000);
        c.setReadTimeout(30000);
        c.setRequestProperty("User-Agent", "ThorDex-updater");
        if (c.getResponseCode() != 200) throw new IOException("download answered " + c.getResponseCode());
        long total = r.size > 0 ? r.size : c.getContentLengthLong(), got = 0;
        try (InputStream in = c.getInputStream(); OutputStream out = new FileOutputStream(to)) {
            byte[] buf = new byte[65536];
            int n, shown = -1;
            while ((n = in.read(buf)) > 0) {
                out.write(buf, 0, n);
                got += n;
                int now = total > 0 ? (int) (got * 100 / total) : 0;
                if (now != shown) { shown = now; progress.at(now / 100.0); }
            }
        }
        if (r.size > 0 && got != r.size) throw new IOException("download stopped early");
    }

    /** Hands the APK to Android's installer, which shows its own confirm screen unless the app may update itself without one. */
    void commit(File apk) throws IOException {
        Context app = a.getApplicationContext();
        if (!listening) {
            listening = true;
            BroadcastReceiver result = new BroadcastReceiver() {
                @Override public void onReceive(Context c, Intent i) {
                    int status = i.getIntExtra(PackageInstaller.EXTRA_STATUS, PackageInstaller.STATUS_FAILURE);
                    if (status == PackageInstaller.STATUS_PENDING_USER_ACTION) {
                        Intent confirm = i.getParcelableExtra(Intent.EXTRA_INTENT);
                        if (Base.shown == 0) a.prefs.edit().putLong("updateChecked", 0).apply(); // nobody to ask now: offered next time the app opens
                        else if (confirm != null) a.startActivity(confirm);
                    } else if (status != PackageInstaller.STATUS_SUCCESS && status != PackageInstaller.STATUS_FAILURE_ABORTED) {
                        a.toast("Update failed: " + i.getStringExtra(PackageInstaller.EXTRA_STATUS_MESSAGE));
                    }
                }
            };
            IntentFilter f = new IntentFilter(INSTALLED);
            if (Build.VERSION.SDK_INT >= 33) app.registerReceiver(result, f, Context.RECEIVER_NOT_EXPORTED);
            else app.registerReceiver(result, f);
        }
        PackageInstaller installer = app.getPackageManager().getPackageInstaller();
        PackageInstaller.SessionParams params = new PackageInstaller.SessionParams(PackageInstaller.SessionParams.MODE_FULL_INSTALL);
        params.setAppPackageName(app.getPackageName());
        if (Build.VERSION.SDK_INT >= 31) params.setRequireUserAction(PackageInstaller.SessionParams.USER_ACTION_NOT_REQUIRED); // Android still asks when it must: STATUS_PENDING_USER_ACTION
        int id = installer.createSession(params);
        try (PackageInstaller.Session s = installer.openSession(id)) {
            try (InputStream in = new FileInputStream(apk); OutputStream out = s.openWrite("app.apk", 0, apk.length())) {
                byte[] buf = new byte[65536];
                int n;
                while ((n = in.read(buf)) > 0) out.write(buf, 0, n);
                s.fsync(out);
            }
            Intent back = new Intent(INSTALLED).setPackage(app.getPackageName());
            int flags = PendingIntent.FLAG_UPDATE_CURRENT | (Build.VERSION.SDK_INT >= 31 ? PendingIntent.FLAG_MUTABLE : 0); // the installer adds its result
            s.commit(PendingIntent.getBroadcast(app, id, back, flags).getIntentSender());
        }
    }

    static String read(InputStream in) throws IOException {
        try (InputStream i = in) {
            ByteArrayOutputStream out = new ByteArrayOutputStream();
            byte[] buf = new byte[16384];
            int n;
            while ((n = i.read(buf)) > 0) out.write(buf, 0, n);
            return out.toString("UTF-8");
        }
    }
}
