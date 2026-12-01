package local.thor.mmochecklist;

import android.app.AlertDialog;

import org.json.JSONArray;
import org.json.JSONObject;

/**
 * The release notes in assets/whatsnew.json ({"releases": [{"version", "date", "notes": [...]}]}, newest first;
 * tools/whatsnew.py adds each release's). Shown once after an update, and in full from Options → What's new.
 */
public final class WhatsNew {
    private WhatsNew() { }

    /** Does a release's note show? Newer than the version last seen (null: none seen yet) and not newer than this one. */
    public static boolean unseen(String version, String lastSeen, String installed) {
        int v = Updater.code(version);
        return v > (lastSeen == null ? -1 : Updater.code(lastSeen)) && v <= Updater.code(installed);
    }

    /**
     * On launch: after an update, the notes of every version since the one last seen; then runs then. A fresh install
     * only remembers its version, since the guide picker opens on first launch and everything in the app is new anyway.
     */
    static void onLaunch(MainActivity a, Runnable then) {
        String installed = Updater.installedName(a), seen = Base.prefs.getString("whatsNewSeen", null);
        Base.prefs.edit().putString("whatsNewSeen", installed).apply();
        String text = installed.equals(seen) || (seen == null && freshInstall(a)) ? "" : text(a, seen, installed);
        if (text.isEmpty()) { then.run(); return; }
        show(a, "What's new in ThorDex " + installed, text).setOnDismissListener(d -> then.run());
    }

    /** Options → What's new: every release. */
    static void showAll(Base a) { show(a, "What's new", text(a, null, null)); }

    static AlertDialog show(Base a, String title, String text) {
        return new AlertDialog.Builder(a).setTitle(title).setMessage(text).setPositiveButton("Close", null).show();
    }

    static boolean freshInstall(Base a) {
        try {
            android.content.pm.PackageInfo p = a.getPackageManager().getPackageInfo(a.getPackageName(), 0);
            return p.firstInstallTime == p.lastUpdateTime; // never updated over an earlier version
        } catch (Exception e) {
            return true;
        }
    }

    /** "1.1.0 · 2026-12-01\n• note…" for each release to show; installed null shows them all. */
    static String text(Base a, String seen, String installed) {
        StringBuilder out = new StringBuilder();
        try {
            JSONArray rs = new JSONObject(Updater.read(a.getAssets().open("whatsnew.json"))).getJSONArray("releases");
            for (int i = 0; i < rs.length(); i++) {
                JSONObject r = rs.getJSONObject(i);
                if (installed != null && !unseen(r.getString("version"), seen, installed)) continue;
                out.append(out.length() > 0 ? "\n\n" : "").append(r.getString("version")).append(" · ").append(r.optString("date"));
                JSONArray notes = r.getJSONArray("notes");
                for (int k = 0; k < notes.length(); k++) out.append("\n• ").append(notes.getString(k));
            }
        } catch (Exception e) {
            android.util.Log.w("ThorDex", "whatsnew.json: " + e);
        }
        return out.toString();
    }
}
