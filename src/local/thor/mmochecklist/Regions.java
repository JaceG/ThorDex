package local.thor.mmochecklist;

import android.app.AlertDialog;
import android.content.Context;
import android.view.Gravity;
import android.view.View;
import android.widget.Button;
import android.widget.LinearLayout;
import android.widget.TextView;

import org.json.JSONArray;
import org.json.JSONObject;

import java.io.File;
import java.io.FileInputStream;
import java.io.IOException;
import java.io.InputStream;
import java.util.ArrayList;
import java.util.Collections;
import java.util.List;

/**
 * PokeMMO's map pictures, one downloadable guide per region (tools/split_regions.py), so the app stays small.
 * assets/regions.json lists them; a downloaded one is files/regions/<id>/, holding the atlas/ and maps/ pictures
 * at the paths the built-in data names. The data itself stays built in: only the pictures wait for a download.
 */
final class Regions {
    static final class Region { String id, name; List<String> regions = new ArrayList<>(); long size; }

    private static List<Region> all;

    private Regions() { }

    /** Every region guide, from assets/regions.json; none in a build that still has the pictures built in. */
    static synchronized List<Region> all(Context c) {
        if (all != null) return all;
        List<Region> out = new ArrayList<>();
        try (InputStream in = c.getAssets().open("regions.json")) {
            JSONArray a = new JSONObject(Updater.read(in)).getJSONArray("regions");
            for (int i = 0; i < a.length(); i++) {
                JSONObject j = a.getJSONObject(i);
                Region r = new Region();
                r.id = j.getString("id"); r.name = j.getString("name"); r.size = j.optLong("size");
                r.regions = Game.strings(j.optJSONArray("regions"));
                out.add(r);
            }
        } catch (Exception e) {
            // no regions.json: the pictures are in the APK
        }
        return all = Collections.unmodifiableList(out);
    }

    static File dir(Context c, String id) { return new File(new File(c.getFilesDir(), "regions"), id); }

    /** The downloaded copy's version, or 0 if it isn't downloaded. */
    static int installed(Context c, String id) {
        try (InputStream in = new FileInputStream(new File(dir(c, id), "pack.json"))) {
            return new JSONObject(Updater.read(in)).optInt("version", 0);
        } catch (Exception e) {
            return 0;
        }
    }

    static boolean has(Context c, Region r) { return installed(c, r.id) > 0; }

    /** The guide with this Atlas or Map tab region's pictures; null for other games, or if none has them. */
    static Region of(Context c, String region) {
        if (region == null || !Base.game.builtIn()) return null; // a hack guide's "Kanto" is its own
        for (Region r : all(c)) if (r.regions.contains(region)) return r;
        return null;
    }

    static Region byId(Context c, String id) {
        for (Region r : all(c)) if (r.id.equals(id)) return r;
        return null;
    }

    /** A built-in file: a picture from whichever downloaded region has it, anything else from the APK. */
    static InputStream open(Context c, String path) throws IOException {
        if (path.startsWith("maps/") || (path.startsWith("atlas/") && path.endsWith(".webp")))
            for (Region r : all(c)) {
                File f = new File(dir(c, r.id), path);
                if (f.isFile()) return new FileInputStream(f);
            }
        return c.getAssets().open(path); // a build with the pictures built in; else FileNotFoundException
    }

    /** "Kanto & Sevii Islands maps (15 MB)" */
    static String label(Region r) { return r.name + " maps (" + Packs.size(r.size) + ")"; }

    /** A region was downloaded or removed: the Atlas and Map tab in both windows look again. */
    static void changed() {
        for (Base w : new Base[]{Base.main, Base.top}) if (w != null && !w.isFinishing()) w.regionsChanged();
    }

    /** Downloads one region with the Add a guide sheet's progress, then shows it. */
    static void download(Base a, Region r) { new AddGuides(a, false, Collections.singletonList(r.id)); }

    /**
     * The panel shown over a map whose region isn't downloaded: what's missing and a button to get it. It covers the
     * map, so the lists beside it (search, places, Follow) keep working.
     */
    static final class Offer {
        final Base a;
        final LinearLayout root;
        final TextView note;
        final Button get;
        Region region;

        Offer(Base a) {
            this.a = a;
            root = a.vbox();
            root.setGravity(Gravity.CENTER);
            root.setBackgroundColor(0xFF1A1A22); // the maps' own background
            root.setPadding(a.dp(24), a.dp(24), a.dp(24), a.dp(24));
            root.setClickable(true); // taps stay off the map beneath
            note = a.label("", 14, false, 0);
            note.setGravity(Gravity.CENTER);
            note.setAlpha(0.7f);
            get = a.button("");
            a.toggle(get, true);
            get.setOnClickListener(v -> { if (region != null) download(a, region); });
            root.addView(get, new LinearLayout.LayoutParams(LinearLayout.LayoutParams.WRAP_CONTENT, LinearLayout.LayoutParams.WRAP_CONTENT));
            LinearLayout.LayoutParams at = new LinearLayout.LayoutParams(LinearLayout.LayoutParams.WRAP_CONTENT, LinearLayout.LayoutParams.WRAP_CONTENT);
            at.topMargin = a.dp(12);
            root.addView(note, at);
            root.setVisibility(View.GONE);
        }

        /** Shows itself if r's pictures aren't downloaded; hides for null (another game) or a downloaded region. */
        void show(Region r) {
            region = r == null || has(a, r) ? null : r;
            root.setVisibility(region == null ? View.GONE : View.VISIBLE);
            if (region == null) return;
            get.setText("Download " + label(region));
            note.setText("PokeMMO's maps download a region at a time, so ThorDex stays small. Once downloaded they "
                    + "work offline. You can remove them in Options.");
        }
    }

    /**
     * Once, after updating from a version that had every region's maps built in: offers the region the player last
     * looked at, so the maps they were using come back with one tap.
     */
    static void offerAfterUpdate(MainActivity a, boolean updated) {
        if (!updated || !Base.game.builtIn() || all(a).isEmpty() || Base.prefs.getBoolean("regionsOffered", false)) return;
        Base.prefs.edit().putBoolean("regionsOffered", true).apply();
        for (Region r : all(a)) if (has(a, r)) return;
        Region r = of(a, lastRegion(a));
        if (r == null) r = all(a).get(0);
        Region pick = r;
        new AlertDialog.Builder(a)
                .setTitle("PokeMMO's maps are a download now")
                .setMessage("To keep ThorDex small, the Atlas and Map tab pictures download a region at a time, and work offline "
                        + "once downloaded. Get the " + label(pick) + " now?\n\nOther regions download from the Atlas, the Map tab or "
                        + "Options → Add a guide.")
                .setPositiveButton("Download", (d, w) -> download(a, pick))
                .setNegativeButton("Later", null)
                .show();
    }

    /** The region the player last looked at: in the Atlas, else on the Map tab, else the checklist's. */
    static String lastRegion(Base a) {
        String atlas = Base.prefs.getString("atlasRegion", null);
        if (atlas != null) return atlas;
        String map = Base.prefs.getString("map", null);
        if (map != null) for (Dex.MapInfo m : a.dex().maps()) if (m.id.equals(map)) return m.region;
        return Base.prefs.getString("region", MainActivity.REGIONS[0]);
    }
}
