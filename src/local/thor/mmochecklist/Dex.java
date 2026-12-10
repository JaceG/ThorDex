package local.thor.mmochecklist;

import android.database.Cursor;
import android.database.sqlite.SQLiteDatabase;
import android.graphics.Bitmap;
import android.graphics.BitmapFactory;
import android.util.LruCache;

import org.json.JSONArray;
import org.json.JSONException;

import java.io.IOException;
import java.io.InputStream;
import java.util.ArrayList;
import java.util.HashMap;
import java.util.HashSet;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.Set;

/**
 * Read-only access to dex.db and the bundled images. tools/import_data.py builds them: Pokémon, encounters and
 * sprites from PokeMMO Hub's pokedex, items from its items page; maps, area shapes and markers from Team Synergy's region maps.
 */
public final class Dex {
    public static final class Mon {
        int id, num, catchRate, hp, sprite; // num: the number shown, the game's own dex number (PokeMMO: the id)
        int[] regional = new int[5]; // number in the Kanto, Johto, Hoenn, Sinnoh and Unova dexes; 0 = not in it
        int[] ev, stats; // a guide's EV yield and base stats, HP Atk Def SpA SpD Spe; null for PokeMMO
        String name, type1, type2, abilities; // abilities: a guide's, "Insomnia, Keen Eye", for searching

        int total() { int t = 0; if (stats != null) for (int x : stats) t += x; return t; }
    }

    /** One encounter: a Pokémon at a place by one method in one season. */
    public static final class Row {
        int mon, horde, min, max;
        String region, place, method, season, morning, day, evening, night, locKey;
        String area, detail, note, needs, kind; // a guide's: area name, rod, static note, HM needed, area kind

        String methodLabel() { return horde > 0 ? "Horde " + horde + "x" : detail != null ? method + " · " + detail : method; }

        /** The chance at one time of day; "Chance" (a guide without times of day) is the same all day. */
        String at(String time) { return "Morning".equals(time) ? morning : "Night".equals(time) ? night : "Evening".equals(time) ? evening : day; }
    }

    /** A guide's move. kind is the guide's code: "p" physical, "s" special, "o" other (status). */
    public static final class Move { String key, name, type, kind, power, accuracy, description, effect; int pp; }

    /** A guide's evolution step: how is its words ("Lv. 18", "Use Odd Souvenir"). */
    public static final class Evo { int from, to; String how; boolean mega; }

    public static final class Item { int id, category, icon, price; String name, description, places, key, move; }

    public static final class MapInfo {
        String id, region, name, image;
        int width, height;
    }

    /** A shape on a map: a tappable place, or a spot that switches to another map (then target is set). */
    public static final class Shape {
        String id, name, kind, locKey, target;
        float[] xs, ys;
    }

    public static final class Marker {
        String label;
        float x, y;
    }

    /** Somewhere the map can jump to: a place's shape, or (for towns that have no shape) a marker's spot. */
    public static final class Place {
        String mapId, areaId, locKey; // areaId and locKey are null for a marker
        float x, y;
    }

    /** Where a game's images come from: the APK's assets for PokeMMO, a pack's folder for the others. */
    interface Files { InputStream open(String path) throws IOException; }

    final SQLiteDatabase db;
    final Files assets;
    final LruCache<Integer, Bitmap> sprites = new LruCache<>(160);
    private List<Mon> all;
    private final Map<Integer, Mon> byId = new HashMap<>();
    private Map<Integer, List<Row>> rowsByMon;
    private Map<String, List<Row>> rowsByPlace;
    private final List<Row> allRows = new ArrayList<>(); // in the game's own order, for a guide's Wild Encounters
    private List<MapInfo> maps;
    private Map<String, Place> placeByKey, placeByName;
    private Boolean ownNumbers, hasInfo;
    private Map<String, Move> moves;
    private List<Evo> evos;
    private Set<String> itemNames;

    Dex(SQLiteDatabase db, Files assets) { this.db = db; this.assets = assets; }

    List<Mon> all() {
        if (all != null) return all;
        all = new ArrayList<>();
        String sql = "SELECT id, name, type1, type2, catch_rate, hp, sprite, kanto_dex, johto_dex, hoenn_dex, sinnoh_dex, unova_dex, "
                + (hasInfo() ? "num, ev, stats, abilities" : ownNumbers() ? "num, NULL, NULL, NULL" : "id, NULL, NULL, NULL")
                + " FROM pokemon ORDER BY id";
        try (Cursor c = db.rawQuery(sql, null)) {
            while (c.moveToNext()) {
                Mon m = new Mon();
                m.id = c.getInt(0); m.name = c.getString(1); m.type1 = c.getString(2); m.type2 = c.getString(3);
                if ("".equals(m.type1)) m.type1 = null; // a bare entry the guide gives no types for
                m.catchRate = c.getInt(4); m.hp = c.getInt(5); m.sprite = c.isNull(6) ? 0 : c.getInt(6);
                for (int r = 0; r < 5; r++) m.regional[r] = c.getInt(7 + r);
                m.num = c.getInt(12);
                m.ev = ints(c.isNull(13) ? null : c.getString(13));
                m.stats = ints(c.isNull(14) ? null : c.getString(14));
                m.abilities = c.isNull(15) ? "" : c.getString(15);
                all.add(m);
                byId.put(m.id, m);
            }
        }
        return all;
    }

    Mon mon(int id) { all(); return byId.get(id); }

    static int[] ints(String csv) {
        if (csv == null || csv.isEmpty()) return null;
        String[] p = csv.split(",");
        int[] out = new int[p.length];
        for (int i = 0; i < p.length; i++) out[i] = Integer.parseInt(p[i].trim());
        return out;
    }

    /** A pack's pokemon table has num, the game's own dex numbers; PokeMMO's numbers are its ids. */
    boolean ownNumbers() {
        if (ownNumbers == null) ownNumbers = hasColumn("pokemon", "num");
        return ownNumbers;
    }

    /** A guide imported with its full entries (stats, abilities, moves...), shown the way the guide shows them. */
    boolean hasInfo() {
        if (hasInfo == null) hasInfo = hasColumn("pokemon", "info");
        return hasInfo;
    }

    private boolean hasColumn(String table, String column) {
        try (Cursor c = db.rawQuery("SELECT 1 FROM pragma_table_info(?) WHERE name=?", new String[]{table, column})) { return c.moveToFirst(); }
    }

    /** The rest of a guide's entry, as the import wrote it (see tools/import_romdocs.py). */
    org.json.JSONObject info(Mon m) {
        try (Cursor c = db.rawQuery("SELECT info FROM pokemon WHERE id=?", new String[]{String.valueOf(m.id)})) {
            return c.moveToFirst() && !c.isNull(0) ? new org.json.JSONObject(c.getString(0)) : new org.json.JSONObject();
        } catch (org.json.JSONException e) {
            return new org.json.JSONObject();
        }
    }

    Move move(String key) {
        if (moves == null) {
            moves = new HashMap<>();
            try (Cursor c = db.rawQuery("SELECT key, name, type, kind, power, accuracy, pp, description, effect FROM move", null)) {
                while (c.moveToNext()) {
                    Move v = new Move();
                    v.key = c.getString(0); v.name = c.getString(1); v.type = c.getString(2); v.kind = c.getString(3);
                    v.power = c.getString(4); v.accuracy = c.getString(5); v.pp = c.getInt(6); v.description = c.getString(7);
                    v.effect = c.getString(8);
                    moves.put(v.key, v);
                }
            }
        }
        return moves.get(key);
    }

    List<Evo> evolutions() {
        if (evos == null) {
            evos = new ArrayList<>();
            try (Cursor c = db.rawQuery("SELECT from_id, to_id, how, mega FROM evolution ORDER BY rowid", null)) {
                while (c.moveToNext()) {
                    Evo e = new Evo();
                    e.from = c.getInt(0); e.to = c.getInt(1); e.how = c.getString(2); e.mega = c.getInt(3) != 0;
                    evos.add(e);
                }
            }
        }
        return evos;
    }

    List<String> itemCategories() {
        List<String> out = new ArrayList<>();
        try (Cursor c = db.rawQuery("SELECT name FROM item_category ORDER BY id", null)) { while (c.moveToNext()) out.add(c.getString(0)); }
        return out;
    }

    /** Every item name the guide lists (empty without an item list): which balls its game has. */
    Set<String> itemNames() {
        if (itemNames == null) {
            itemNames = new HashSet<>();
            if (hasColumn("item", "name"))
                try (Cursor c = db.rawQuery("SELECT name FROM item", null)) { while (c.moveToNext()) itemNames.add(c.getString(0)); }
        }
        return itemNames;
    }

    List<Item> items() {
        List<Item> out = new ArrayList<>();
        String key = hasColumn("item", "key") ? "key" : "NULL"; // packs from before item keys
        String move = hasColumn("item", "move") ? "move" : "NULL"; // and before a TM's move
        try (Cursor c = db.rawQuery("SELECT id, name, category, description, icon, price, places, " + key + ", " + move + " FROM item ORDER BY id", null)) {
            while (c.moveToNext()) {
                Item it = new Item();
                it.id = c.getInt(0); it.name = c.getString(1); it.category = c.getInt(2); it.description = c.getString(3);
                it.icon = c.isNull(4) ? -1 : c.getInt(4); it.price = c.isNull(5) ? 0 : c.getInt(5); it.places = c.getString(6);
                it.key = c.getString(7); it.move = c.getString(8);
                out.add(it);
            }
        }
        return out;
    }

    /** A guide's Info section (tutors, move, ability and item changes...), or null when the guide has none. */
    org.json.JSONObject guideInfo() {
        try (InputStream in = assets.open("info.json")) {
            java.io.ByteArrayOutputStream out = new java.io.ByteArrayOutputStream();
            byte[] buf = new byte[16384];
            int n;
            while ((n = in.read(buf)) > 0) out.write(buf, 0, n);
            return new org.json.JSONObject(out.toString("UTF-8"));
        } catch (IOException | org.json.JSONException e) {
            return null;
        }
    }

    Bitmap itemIcon(Item it) {
        if (it.icon < 0) return null;
        try (InputStream in = assets.open("items/" + it.icon + ".png")) {
            Bitmap b = BitmapFactory.decodeStream(in);
            return b == null ? null : Bitmap.createScaledBitmap(b, b.getWidth() * 2, b.getHeight() * 2, false); // pixel art, kept sharp
        } catch (IOException e) {
            return null;
        }
    }

    /** All 33,000-odd encounter rows, read once and kept: filtering them in memory is quicker than asking SQLite. */
    private void loadRows() {
        if (rowsByMon != null) return;
        rowsByMon = new HashMap<>();
        rowsByPlace = new HashMap<>();
        // rowid keeps the Hub's own order (Route 2 before Route 11); regions go in game order
        String sql = "SELECT pokemon_id, region, name_full, method, horde, min_level, max_level, season, morning, day, night, loc_key, "
                + (hasInfo() ? "name, detail, note, needs, kind" : "name, NULL, NULL, NULL, NULL")
                + (hasColumn("location", "evening") ? ", evening" : ", NULL") + " FROM location ORDER BY CASE region WHEN 'Kanto' THEN 0 WHEN 'Johto' THEN 1 WHEN 'Hoenn' THEN 2"
                + " WHEN 'Sinnoh' THEN 3 ELSE 4 END, rowid";
        try (Cursor c = db.rawQuery(sql, null)) {
            while (c.moveToNext()) {
                Row r = new Row();
                r.mon = c.getInt(0); r.region = c.getString(1); r.place = c.getString(2); r.method = c.getString(3);
                r.horde = c.getInt(4); r.min = c.getInt(5); r.max = c.getInt(6); r.season = c.getString(7);
                r.morning = c.getString(8); r.day = c.getString(9); r.night = c.getString(10); r.locKey = c.getString(11);
                r.area = c.getString(12); r.detail = c.getString(13); r.note = c.getString(14); r.needs = c.getString(15); r.kind = c.getString(16);
                r.evening = c.getString(17);
                rowsByMon.computeIfAbsent(r.mon, k -> new ArrayList<>()).add(r);
                allRows.add(r);
                rowsByPlace.computeIfAbsent(r.locKey, k -> new ArrayList<>()).add(r);
            }
        }
    }

    /** What the search box looks in: a guide's search finds names, types and abilities, as the guide's own does. */
    String searchText(Mon m) { return hasInfo() ? m.name + " " + m.type1 + " " + m.type2 + " " + m.abilities : m.name; }

    /** Every encounter passing the filters, in the game's own order (area by area). */
    List<Row> rowsMatching(Filters f) {
        loadRows();
        List<Row> out = new ArrayList<>();
        for (Row r : allRows) {
            Mon m = mon(r.mon);
            if (m != null && f.monPasses(searchText(m), m.type1, m.type2, m.ev) && passes(f, r)) out.add(r);
        }
        return out;
    }

    static final String[] TIMES4 = {"Morning", "Day", "Evening", "Night"};

    static boolean passes(Filters f, Row r) {
        return r.evening == null ? f.rowPasses(r.method, r.horde, r.season, r.morning, r.day, r.night)
                : f.rowPasses(r.method, r.horde, r.season, TIMES4, new String[]{r.morning, r.day, r.evening, r.night});
    }

    /** Where one Pokémon is found, after the filters. */
    List<Row> rowsFor(Mon m, Filters f) {
        loadRows();
        List<Row> out = new ArrayList<>();
        List<Row> rows = rowsByMon.get(m.id);
        if (rows != null) for (Row r : rows) if (passes(f, r)) out.add(r);
        return out;
    }

    /** The Pokémon to list: name and type always count; rarity, method and time count once one of them is set. */
    List<Mon> matching(Filters f) {
        List<Mon> out = new ArrayList<>();
        boolean byEncounter = f.encounterFiltersOn();
        if (byEncounter) loadRows();
        for (Mon m : all()) {
            if (!f.monPasses(searchText(m), m.type1, m.type2, m.ev)) continue;
            if (byEncounter) {
                boolean found = false;
                List<Row> rows = rowsByMon.get(m.id);
                if (rows != null) for (Row r : rows) if (passes(f, r)) { found = true; break; }
                if (!found) continue;
            }
            out.add(m);
        }
        return out;
    }

    /** A scope key can name several places (an Atlas map that shows a cave's hole and its floors), joined by this. */
    public static final String PLACES = "\n";

    /** Whether a place is one the scope key names. */
    public static boolean inPlaces(String key, String locKey) { return key != null && java.util.Arrays.asList(key.split(PLACES)).contains(locKey); }

    /** The encounters at the places a scope key names, after the filters. */
    List<Row> rowsAt(String locKey, Filters f) {
        loadRows();
        List<Row> out = new ArrayList<>();
        for (String k : locKey == null ? new String[0] : locKey.split(PLACES)) {
            List<Row> rows = rowsByPlace.get(k);
            if (rows != null) for (Row r : rows) {
                Mon m = mon(r.mon);
                if (m != null && f.monPasses(searchText(m), m.type1, m.type2, m.ev) && passes(f, r)) out.add(r);
            }
        }
        return out;
    }

    /** The encounter place an Atlas map is, by name (a loc_key is "region|cleaned name"), or null. */
    String placeKeyFor(String mapName) {
        loadRows();
        String tail = "|" + clean(mapName);
        for (String k : rowsByPlace.keySet()) if (k.endsWith(tail)) return k;
        return null;
    }

    /** The Pokémon at one place, each once, after the filters. */
    List<Mon> monsAt(String locKey, Filters f) {
        List<Mon> out = new ArrayList<>();
        for (Row r : rowsAt(locKey, f)) { Mon m = mon(r.mon); if (!out.contains(m)) out.add(m); }
        return out;
    }

    /** Every place that has an encounter passing the filters. */
    Set<String> placesMatching(Filters f) {
        loadRows();
        Set<String> out = new HashSet<>();
        for (Map.Entry<String, List<Row>> e : rowsByPlace.entrySet()) {
            for (Row r : e.getValue()) {
                Mon m = mon(r.mon);
                if (m != null && f.monPasses(searchText(m), m.type1, m.type2, m.ev) && passes(f, r)) { out.add(e.getKey()); break; }
            }
        }
        return out;
    }

    // ---------- maps ----------

    private void loadPlaces() {
        if (placeByKey != null) return;
        placeByKey = new HashMap<>();
        placeByName = new HashMap<>();
        // markers first, so a place's shape wins over a marker of the same name
        try (Cursor c = db.rawQuery("SELECT m.region, k.label, k.map_id, k.x, k.y FROM marker k JOIN map m ON m.id = k.map_id", null)) {
            while (c.moveToNext()) {
                Place p = new Place();
                p.mapId = c.getString(2); p.x = c.getFloat(3); p.y = c.getFloat(4);
                placeByName.put(c.getString(0) + "|" + clean(c.getString(1)), p);
            }
        }
        try (Cursor c = db.rawQuery("SELECT id, map_id, loc_key, name_key FROM area ORDER BY rowid DESC", null)) {
            while (c.moveToNext()) { // newest first, so the first area listed for a key is the one kept
                Place p = new Place();
                p.areaId = c.getString(0); p.mapId = c.getString(1); p.locKey = c.isNull(2) ? null : c.getString(2);
                if (!c.isNull(2)) { placeByKey.put(c.getString(2), p); placeByName.put(c.getString(2), p); }
                placeByName.put(c.getString(3), p);
            }
        }
    }

    /** The map place for an encounter row's location, or null if the map has no shape for it. */
    Place placeFor(String locKey) { loadPlaces(); return locKey == null ? null : placeByKey.get(locKey); }

    /** The map that has the most of these places on it, or null if no map has any. */
    String bestMapFor(Set<String> locKeys) {
        loadPlaces();
        Map<String, Integer> count = new HashMap<>();
        for (String key : locKeys) {
            Place p = placeByKey.get(key);
            if (p != null) count.merge(p.mapId, 1, Integer::sum);
        }
        String best = null;
        for (MapInfo m : maps()) if (count.containsKey(m.id) && (best == null || count.get(m.id) > count.get(best))) best = m.id;
        return best;
    }

    /** The map place for a name as the checklist writes it ("ROUTE 24", "PEWTER CITY"), or null. */
    Place placeNamed(String region, String name) { loadPlaces(); return placeByName.get(region + "|" + clean(name)); }

    List<MapInfo> maps() {
        if (maps != null) return maps;
        maps = new ArrayList<>();
        try (Cursor c = db.rawQuery("SELECT id, region, name, image, width, height FROM map ORDER BY position", null)) {
            while (c.moveToNext()) {
                MapInfo m = new MapInfo();
                m.id = c.getString(0); m.region = c.getString(1); m.name = c.getString(2); m.image = c.getString(3);
                m.width = c.getInt(4); m.height = c.getInt(5);
                maps.add(m);
            }
        }
        return maps;
    }

    /** Games without maps get no Map tab, no Hunt layout and no Show on map. */
    boolean hasMaps() { return !maps().isEmpty(); }

    /** Tappable places first, then the spots that switch to another map. */
    List<Shape> shapes(String mapId) {
        List<Shape> out = new ArrayList<>();
        try (Cursor c = db.rawQuery("SELECT id, name, kind, loc_key, points FROM area WHERE map_id=?", new String[]{mapId})) {
            while (c.moveToNext()) {
                Shape s = new Shape();
                s.id = c.getString(0); s.name = c.getString(1); s.kind = c.getString(2); s.locKey = c.getString(3);
                if (points(s, c.getString(4))) out.add(s);
            }
        }
        try (Cursor c = db.rawQuery("SELECT label, target_map, points FROM switch WHERE map_id=?", new String[]{mapId})) {
            while (c.moveToNext()) {
                Shape s = new Shape();
                s.name = c.getString(0); s.target = c.getString(1);
                if (points(s, c.getString(2))) out.add(s);
            }
        }
        return out;
    }

    private static boolean points(Shape s, String json) {
        try {
            JSONArray a = new JSONArray(json);
            s.xs = new float[a.length()];
            s.ys = new float[a.length()];
            for (int i = 0; i < a.length(); i++) {
                s.xs[i] = (float) a.getJSONArray(i).getDouble(0);
                s.ys[i] = (float) a.getJSONArray(i).getDouble(1);
            }
            return a.length() >= 3;
        } catch (JSONException e) {
            return false; // one bad shape shouldn't take the map down
        }
    }

    List<Marker> markers(String mapId) {
        List<Marker> out = new ArrayList<>();
        try (Cursor c = db.rawQuery("SELECT label, x, y FROM marker WHERE map_id=?", new String[]{mapId})) {
            while (c.moveToNext()) {
                Marker m = new Marker();
                m.label = c.getString(0); m.x = c.getFloat(1); m.y = c.getFloat(2);
                out.add(m);
            }
        }
        return out;
    }

    Bitmap mapImage(MapInfo m) {
        BitmapFactory.Options o = new BitmapFactory.Options();
        o.inPreferredConfig = Bitmap.Config.RGB_565; // the maps are opaque; this halves the memory of a 3076x1924 image
        try (InputStream in = assets.open(m.image)) {
            return BitmapFactory.decodeStream(in, null, o);
        } catch (IOException e) {
            return null;
        }
    }

    /** Null when there is no sprite for this Pokémon (a few event forms). */
    Bitmap sprite(Mon m) { return sprite(m, ""); }

    /** A guide's other sprites: suffix "b" back, "s" shiny, "bs" shiny back. */
    Bitmap sprite(Mon m, String suffix) {
        if (m.sprite == 0) return null;
        int key = m.sprite * 4 + (suffix.contains("b") ? 1 : 0) + (suffix.contains("s") ? 2 : 0);
        Bitmap b = sprites.get(key);
        if (b != null) return b;
        try (InputStream in = assets.open(String.format(Locale.US, "sprites/%03d%s.png", m.sprite, suffix))) {
            b = BitmapFactory.decodeStream(in);
        } catch (IOException e) {
            return null;
        }
        // 64 px hack sprites: doubled without smoothing, so the pixel art stays sharp when the screen scales it up
        if (b != null && b.getWidth() < 100) b = Bitmap.createScaledBitmap(b, b.getWidth() * 2, b.getHeight() * 2, false);
        if (b != null) sprites.put(key, b);
        return b;
    }

    // ---------- small pure helpers (covered by test/SelfCheck.java) ----------

    /** How place names are compared: lowercase letters and digits only. Must match clean() in tools/import_data.py. */
    public static String clean(String name) { return name.toLowerCase(Locale.US).replaceAll("[^a-z0-9]+", " ").trim(); }

    /** Is the point inside the polygon? (Even-odd rule.) */
    public static boolean inside(float[] xs, float[] ys, float x, float y) {
        boolean in = false;
        for (int i = 0, j = xs.length - 1; i < xs.length; j = i++) {
            if ((ys[i] > y) != (ys[j] > y) && x < (xs[j] - xs[i]) * (y - ys[i]) / (ys[j] - ys[i]) + xs[i]) in = !in;
        }
        return in;
    }

    public static String levels(int min, int max) { return min == max ? String.valueOf(min) : min + "-" + max; }

    /** "National #010 · Kanto #010 · Johto #024 · Unova #208", leaving out the regional dexes it isn't in. */
    public static String dexLine(int id, int[] regional) {
        StringBuilder b = new StringBuilder("National ").append(number(id));
        for (int r = 0; r < regional.length; r++)
            if (regional[r] != 0) b.append(" · ").append(MainActivity.REGIONS[r]).append(" ").append(number(regional[r]));
        return b.toString();
    }

    public static String number(int id) { return id <= 0 ? "#—" : String.format(Locale.US, "#%03d", id); } // 0: a pack entry with no number

    /**
     * Catch chance in percent, the way PokeMMO Hub's pokedex page works it out: it uses the Pokémon's base HP
     * stat as its full health, so "1 HP" means 1 out of that number. Sleep doubles the chance.
     */
    public static double catchChance(int catchRate, int baseHp, boolean fullHp, double ball, boolean asleep) {
        int hp = fullHp ? baseHp : 1;
        double d = (3.0 * baseHp - 2.0 * hp) * catchRate * ball / (3.0 * baseHp) * (asleep ? 2 : 1);
        return d >= 255 ? 100 : Math.round(d / 255 * 1000) / 10.0;
    }

    public static String percent(double p) { return p == Math.rint(p) ? (int) p + "%" : p + "%"; }
}
