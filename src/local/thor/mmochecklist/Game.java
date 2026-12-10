package local.thor.mmochecklist;

import org.json.JSONObject;

import java.io.File;
import java.io.FileInputStream;
import java.io.IOException;
import java.util.ArrayList;
import java.util.List;

/**
 * One guide the app can show. PokeMMO is built into the APK; every other game is a pack in files/packs/<id>/ with a
 * pack.json ({"id", "name", "platform", "version"}), its dex.db and its images.
 */
final class Game {
    static final String BUILT_IN = "mmo";

    final String id, name, platform; // platform: "gba", "gbc"... shown in the list, and later a hint for the emulator
    final File dir; // null for the built-in game, whose files are the APK's assets
    final int version; // a pack's version, compared with packs.json to offer updates; 0 for the built-in game
    String credit = ""; // where a pack's data comes from, shown in Options
    /** The tabs this game has, in rail order: checklist, map, dex, wild, items, filters. */
    List<String> tabs = java.util.Arrays.asList("checklist", "map", "dex", "wild", "items", "atlas", "filters");
    /** A guide's filter groups and its own methods and types; null for PokeMMO, which has its own. */
    List<String> filters;
    String[] methods, types;
    /** A guide's times of day as its page shows them (Morning, Day, Night; Day, Night; or none), and its region's name. */
    String[] times = {};
    String region = "";
    /** A guide's game versions or modes as its page's switch shows them: [folder, label, what it changes (or "")],
     *  the first at the pack's root; and what Options calls them. */
    List<String[]> versions = new ArrayList<>();
    String versionsTitle = "Game version";
    RogueRun rogueRun; // Emerald Rogue: where its run sits in memory, beside Follow (pack.json "rogueRun"); null if none
    int followAt; // Follow: where this game keeps the map you're on, or (GBA) its SaveBlock1 pointer (pack.json "followAt"); 0 if not given
    /** The guide's note on when each time of day is: "Morning 6:00 AM – 9:59 AM · Day …", or "". */
    String dayparts = "";

    Game(String id, String name, String platform, File dir, int version) {
        this.id = id; this.name = name; this.platform = platform; this.dir = dir; this.version = version;
    }

    boolean builtIn() { return dir == null; }

    /** The built-in game first, then every installed pack by name. A pack whose pack.json can't be read is left out. */
    static List<Game> installed(File filesDir) {
        List<Game> out = new ArrayList<>();
        out.add(new Game(BUILT_IN, "PokeMMO", "", null, 0));
        File[] packs = new File(filesDir, "packs").listFiles(File::isDirectory);
        List<Game> found = new ArrayList<>();
        if (packs != null) for (File d : packs) {
            try {
                found.add(parse(read(new File(d, "pack.json")), d));
            } catch (Exception e) {
                // a half-installed or broken pack: skip it rather than stop the app
            }
        }
        found.sort((x, y) -> x.name.compareToIgnoreCase(y.name));
        out.addAll(found);
        return out;
    }

    /** The folder's name must be the pack's id, so a pack can't pose as another one. */
    static Game parse(String json, File dir) throws org.json.JSONException {
        JSONObject j = new JSONObject(json);
        String id = j.getString("id");
        if (!id.matches("[a-z0-9-]+") || id.equals(BUILT_IN) || (dir != null && !dir.getName().equals(id)))
            throw new org.json.JSONException("bad pack id " + id);
        Game g = new Game(id, j.getString("name"), j.optString("platform", ""), dir, j.optInt("version", 0));
        g.credit = j.optString("credit", "");
        if (j.has("tabs")) g.tabs = strings(j.getJSONArray("tabs"));
        if (j.has("filters")) {
            g.filters = strings(j.getJSONArray("filters"));
            g.methods = strings(j.optJSONArray("methods")).toArray(new String[0]);
            g.types = strings(j.optJSONArray("types")).toArray(new String[0]);
            g.times = strings(j.optJSONArray("times")).toArray(new String[0]);
            g.region = j.optString("region", "");
        }
        org.json.JSONArray vs = j.optJSONArray("versions");
        if (vs != null) for (int i = 0; i < vs.length(); i++) {
            String folder = vs.getJSONArray(i).getString(0);
            if (!folder.matches("[a-z0-9]*")) throw new org.json.JSONException("bad version " + folder);
            g.versions.add(new String[]{folder, vs.getJSONArray(i).getString(1), vs.getJSONArray(i).optString(2, "")});
        }
        g.versionsTitle = j.optString("versionsTitle", g.versionsTitle);
        g.followAt = j.optInt("followAt", 0);
        try { if (j.has("rogueRun")) g.rogueRun = RogueRun.parse(j.getJSONObject("rogueRun")); }
        catch (org.json.JSONException | RuntimeException e) { g.rogueRun = null; } // a run we can't read: the guide works without it
        org.json.JSONArray dp = j.optJSONArray("dayparts");
        List<String> parts = new ArrayList<>();
        for (int i = 0; dp != null && i < dp.length(); i++) parts.add(dp.getJSONArray(i).optString(0) + " " + dp.getJSONArray(i).optString(1));
        g.dayparts = String.join(" · ", parts);
        return g;
    }

    static List<String> strings(org.json.JSONArray a) {
        List<String> out = new ArrayList<>();
        if (a != null) for (int i = 0; i < a.length(); i++) out.add(a.optString(i));
        return out;
    }

    static Game find(List<Game> games, String id) {
        for (Game g : games) if (g.id.equals(id)) return g;
        return games.get(0);
    }

    private static String read(File f) throws IOException {
        try (FileInputStream in = new FileInputStream(f)) { return Updater.read(in); }
    }
}
