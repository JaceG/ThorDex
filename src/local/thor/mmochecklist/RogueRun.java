package local.thor.mmochecklist;

import java.util.ArrayList;
import java.util.HashMap;
import java.util.List;
import java.util.Map;

/**
 * Emerald Rogue's run, read from the game's memory beside Follow (pack.json "rogueRun", tools/import_exrom.py:
 * rogue_run): the room you're in, its wild Pokémon, and the rooms ahead on the adventure path. The run's two blocks
 * (gRogueRun up to adventureRoomId, gRogueAdvPath up to roomCount) are decoded here; anything that doesn't fit a run in
 * progress decodes to null, and the Atlas then shows nothing.
 */
public final class RogueRun {
    // where (pack.json): gRogueRun and its fields; gRogueAdvPath, its rooms and their fields
    public int run, wild, grass, water, room, path, rooms, roomSize, count, x, idx, param, type;
    public String[] types = {}, routes = {}, rests = {}, teams = {};
    public String[][] legends = {}; // [species, map]
    public Map<Integer, String> fixed = new HashMap<>(), species = new HashMap<>();

    /** A room on the path: what it is, the map it sends you to ("6.24", or null), and what's known of it. */
    public static final class Room {
        public final String label, map, note;
        Room(String label, String map, String note) { this.label = label; this.map = map; this.note = note; }
    }

    /** A run as read: the map of the room you're in, its wild Pokémon ("Grass"/"Water", name), the steps ahead. */
    public static final class State {
        public String here;
        public final List<String[]> wild = new ArrayList<>();
        public final List<List<Room>> ahead = new ArrayList<>();

        /** What the Atlas shows of it, to redraw only when that changes. */
        String sig() {
            StringBuilder b = new StringBuilder(here);
            for (String[] w : wild) b.append('|').append(w[1]);
            for (List<Room> step : ahead) for (Room r : step) b.append('/').append(r.label).append(r.map).append(r.note);
            return b.toString();
        }
    }

    static RogueRun parse(org.json.JSONObject j) throws org.json.JSONException {
        RogueRun r = new RogueRun();
        r.run = j.getInt("run"); r.wild = j.getInt("wild"); r.grass = j.getInt("grass"); r.water = j.getInt("water");
        r.room = j.getInt("room"); r.path = j.getInt("path"); r.rooms = j.getInt("rooms"); r.roomSize = j.getInt("roomSize");
        r.count = j.getInt("count"); r.x = j.getInt("x"); r.idx = j.getInt("idx"); r.param = j.getInt("param"); r.type = j.getInt("type");
        r.types = strings(j.getJSONArray("types")); r.routes = strings(j.getJSONArray("routes"));
        r.rests = strings(j.getJSONArray("rests")); r.teams = strings(j.getJSONArray("teams"));
        org.json.JSONArray l = j.getJSONArray("legends");
        r.legends = new String[l.length()][];
        for (int i = 0; i < l.length(); i++) r.legends[i] = new String[]{l.getJSONArray(i).getString(0), l.getJSONArray(i).getString(1)};
        org.json.JSONObject f = j.getJSONObject("fixed"), s = j.getJSONObject("species");
        for (java.util.Iterator<String> k = f.keys(); k.hasNext(); ) { String t = k.next(); r.fixed.put(Integer.parseInt(t), f.getString(t)); }
        for (java.util.Iterator<String> k = s.keys(); k.hasNext(); ) { String t = k.next(); r.species.put(Integer.parseInt(t), s.getString(t)); }
        return r;
    }

    static String[] strings(org.json.JSONArray a) throws org.json.JSONException {
        String[] out = new String[a.length()];
        for (int i = 0; i < out.length; i++) out[i] = a.getString(i);
        return out;
    }

    /** Follow's reads: {address, length} of the run's two blocks. */
    int[] blocks() { return new int[]{run, room + 1, path, count + 1}; }

    /** The run in the two blocks, or null when they hold none (no run, the hub, a path not generated yet). */
    public State decode(byte[] runB, byte[] pathB) {
        if (runB == null || pathB == null || runB.length <= room || pathB.length <= count) return null;
        int n = pathB[count] & 255, cur = runB[room] & 255;
        if (n == 0 || n > 32 || cur >= n || rooms + roomSize * n > pathB.length) return null;
        State s = new State();
        s.here = mapOf(pathB, cur);
        if (s.here == null) return null;
        if (at(pathB, cur, type) == 1) // a route: its wild Pokémon, rolled as you picked it
            for (int i = 0; i < grass + water && wild + 2 * i + 1 < runB.length; i++) {
                String name = species.get(u16(runB, wild + 2 * i));
                if (name != null) s.wild.add(new String[]{i < grass ? "Grass" : "Water", name});
            }
        for (int col = (byte) at(pathB, cur, x) - 1; col >= 0; col--) { // the path runs down to the boss at x 0
            List<Room> step = new ArrayList<>();
            for (int i = 0; i < n; i++) {
                int t = at(pathB, i, type);
                if ((byte) at(pathB, i, x) != col || t == 0 || t >= types.length) continue; // 0: a crossing, no room
                int p = u16(pathB, rooms + roomSize * i + param);
                String note = t == 3 && at(pathB, i, idx) < legends.length ? legends[at(pathB, i, idx)][0]
                        : t == 6 || t == 7 ? species.get(p)
                        : t == 1 ? "No wild Pokémon yet: the game picks them as you head in" : null;
                step.add(new Room(types[t], mapOf(pathB, i), note));
            }
            if (!step.isEmpty()) s.ahead.add(step);
        }
        return s;
    }

    int at(byte[] b, int room, int field) { return b[rooms + roomSize * room + field] & 255; }

    /** The map a room sends you to, as ApplyCurrentNodeWarp picks it; null for a boss (its room depends on the badge). */
    String mapOf(byte[] b, int i) {
        int t = at(b, i, type), k = at(b, i, idx);
        String[] table = t == 1 ? routes : t == 2 ? rests : t == 5 ? teams : null;
        if (table != null) return k < table.length ? table[k] : null;
        if (t == 3) return k < legends.length ? legends[k][1] : null;
        return fixed.get(t);
    }

    static int u16(byte[] b, int o) { return (b[o] & 255) | (b[o + 1] & 255) << 8; }
}
