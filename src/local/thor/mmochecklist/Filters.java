package local.thor.mmochecklist;

import java.util.ArrayList;
import java.util.Calendar;
import java.util.HashSet;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.Set;
import java.util.TimeZone;

/**
 * The one set of filters shared by the map and the Pokédex. Every chip has three states: off, show only, hide.
 * Plain Java with no Android classes, so build.sh's self-check can run it on the Mac.
 * FILTERS.md lists the groups that are switched off and what each needs.
 */
public final class Filters {
    public static final int OFF = 0, ONLY = 1, HIDE = 2;

    public static final class Group {
        public final String key, label;
        public final String[] values;
        /** Switched-off groups keep their place here so turning one on is a one-word change. */
        public final boolean enabled;
        final Map<String, Integer> state = new LinkedHashMap<>();

        Group(String key, String label, boolean enabled, String... values) {
            this.key = key; this.label = label; this.enabled = enabled; this.values = values;
        }

        public int get(String value) { Integer s = state.get(value); return s == null ? OFF : s; }

        /** off -> show only -> hide -> off */
        public void cycle(String value) { set(value, (get(value) + 1) % 3); }

        public void set(String value, int s) { if (s == OFF) state.remove(value); else state.put(value, s); }

        boolean any(int s) { return state.containsValue(s); }

        public boolean active() { return !state.isEmpty(); }

        /** For a thing with one value (a season, a method). */
        boolean passes(String value) {
            int s = get(value);
            return s != HIDE && (s == ONLY || !any(ONLY));
        }

        /** For a thing with several values where one hidden value is enough to hide it (a Pokémon's types). */
        boolean passesAny(String... values) {
            boolean picked = !any(ONLY);
            for (String v : values) {
                if (v == null) continue;
                if (get(v) == HIDE) return false;
                if (get(v) == ONLY) picked = true;
            }
            return picked;
        }
    }

    public static final String[] TIMES = {"Morning", "Day", "Night"};
    public static final String[] SEASONS = {"Spring", "Summer", "Autumn", "Winter"};

    public static final String[] EVS = {"HP", "Atk", "Def", "SpA", "SpD", "Spe"};

    public final Group type, rarity, method, time, season, hordeSize, eggGroup, shinyTier, heldItem, ev;
    public final Group[] groups;

    /** PokeMMO's filters. */
    public Filters() {
        type = new Group("type", "Type", true, "Normal", "Fire", "Water", "Grass", "Electric", "Ice", "Fighting",
                "Poison", "Ground", "Flying", "Psychic", "Bug", "Rock", "Ghost", "Dragon", "Dark", "Steel");
        rarity = new Group("rarity", "Rarity", true, "Very Common", "Common", "Uncommon", "Rare", "Very Rare",
                "Special", "Lure", "Horde");
        method = new Group("method", "Method", true, "Grass", "Water", "Cave", "Rocks", "Inside", "Old Rod",
                "Good Rod", "Super Rod", "Honey Tree", "Dark Grass", "Fishing", "Shadow", "Dust Cloud", "Headbutt");
        time = new Group("time", "Time of day", true, TIMES);
        season = new Group("season", "Season", true, SEASONS);
        // Switched off (Jace, 2026-11-26). The data for each is already in dex.db; see FILTERS.md.
        hordeSize = new Group("hordeSize", "Horde size", false, "3x", "5x");
        eggGroup = new Group("eggGroup", "Egg group", false);
        shinyTier = new Group("shinyTier", "Shiny tier", false);
        heldItem = new Group("heldItem", "Held item", false);
        ev = new Group("ev", "EV yield", false, EVS);
        groups = new Group[]{type, rarity, method, time, season, hordeSize, eggGroup, shinyTier, heldItem, ev};
    }

    /** A guide's own filters: only the groups it lists ("method", "time", "type", "ev"), with its methods and types. */
    public Filters(List<String> shown, String[] methods, String[] types, String[] times) {
        type = new Group("type", "Type", shown.contains("type"), types);
        rarity = new Group("rarity", "Rarity", false);
        method = new Group("method", "Where it appears", shown.contains("method"), methods);
        time = new Group("time", "Time of day", shown.contains("time") && times.length > 0, times);
        season = new Group("season", "Season", false, SEASONS);
        hordeSize = new Group("hordeSize", "Horde size", false);
        eggGroup = new Group("eggGroup", "Egg group", false);
        shinyTier = new Group("shinyTier", "Shiny tier", false);
        heldItem = new Group("heldItem", "Held item", false);
        ev = new Group("ev", "EV yield", shown.contains("ev"), EVS);
        groups = new Group[]{type, rarity, method, time, season, hordeSize, eggGroup, shinyTier, heldItem, ev};
    }

    public String name = "";
    public boolean markers = true;
    /** Switched off: Synergy's suggested paths (only Johto has one). */
    public static final boolean PATHS_ENABLED = false;

    // ---------- matching ----------

    /** Name and type: the filters that are about the Pokémon itself. */
    public boolean monPasses(String monName, String type1, String type2) { return monPasses(monName, type1, type2, null); }

    /** ev: the Pokémon's EV yield in EVS order, or null when the game has none. */
    public boolean monPasses(String monName, String type1, String type2, int[] evYield) {
        if (!name.isEmpty() && !monName.toLowerCase(Locale.US).contains(name.trim().toLowerCase(Locale.US))) return false;
        if (!type.passesAny(type1, type2)) return false;
        if (!ev.active() || evYield == null) return true;
        String[] gives = new String[EVS.length];
        for (int i = 0; i < EVS.length && i < evYield.length; i++) if (evYield[i] > 0) gives[i] = EVS[i];
        return ev.passesAny(gives);
    }

    /**
     * One encounter row: a Pokémon at a place by one method in one season, with its chance in the morning, by day
     * and at night ("--" when it doesn't appear then). A row marked season "Any" is there in every season.
     */
    public boolean rowPasses(String rowMethod, int horde, String rowSeason, String morning, String day, String night) {
        return rowPasses(rowMethod, horde, rowSeason, TIMES, new String[]{morning, day, night});
    }

    /** The same, over a guide's own times of day (Silver Mirror has an Evening). */
    public boolean rowPasses(String rowMethod, int horde, String rowSeason, String[] times, String[] chances) {
        if (!"Any".equals(rowSeason) && !season.passes(rowSeason)) return false;
        if (horde == 0 && !method.passes(rowMethod)) return false;
        if (horde != 0 && method.any(ONLY)) return false; // hordes are not one of the method chips
        if (hordeSize.enabled && horde != 0 && !hordeSize.passes(horde + "x")) return false;

        // Times: the row passes if it appears at one or more of the times still allowed.
        // Rarity: judged over those same times. Shown if any of its rarities is picked; hidden only when every
        // rarity it has is hidden (Pidgey can be Very Common by day and Uncommon at night in the same row).
        boolean appears = false, rarityPicked = !rarity.any(ONLY), allHidden = true;
        for (int t = 0; t < times.length; t++) {
            if (!time.passes(times[t]) || chances[t] == null || chances[t].equals("--")) continue;
            appears = true;
            String word = horde != 0 ? "Horde" : rarityWord(chances[t]);
            int s = word == null ? OFF : rarity.get(word);
            if (s == ONLY) rarityPicked = true;
            if (s != HIDE) allHidden = false;
        }
        return appears && rarityPicked && !allHidden;
    }

    /** True when a filter that judges encounters (not just the Pokémon) is on. Season alone doesn't count. */
    public boolean encounterFiltersOn() { return rarity.active() || method.active() || time.active(); }

    /**
     * True when the map should light up matching places: a name, type, rarity or method is set. Time of day and
     * season still decide what counts as a match, but by themselves they would light up nearly every place.
     */
    public boolean narrowing() { return !name.trim().isEmpty() || type.active() || rarity.active() || method.active() || ev.active(); }

    public int activeCount() {
        int n = name.trim().isEmpty() ? 0 : 1;
        for (Group g : groups) if (g.enabled) n += g.state.size();
        return n;
    }

    public void clear() {
        name = "";
        for (Group g : groups) g.state.clear();
    }

    /**
     * The rarity word for an encounter chance. The game's words follow the percentage: matching Team Synergy's
     * words against PokeMMO Hub's percentages row by row (2026-11-26) put about 94% of rows in these bands.
     */
    public static String rarityWord(String chance) {
        if (chance == null) return null;
        if (chance.equals("Lure") || chance.equals("Special")) return chance;
        if (!chance.endsWith("%")) return null;
        double p;
        try { p = Double.parseDouble(chance.substring(0, chance.length() - 1)); } catch (NumberFormatException e) { return null; }
        return p >= 20 ? "Very Common" : p >= 10 ? "Common" : p >= 5 ? "Uncommon" : p >= 2 ? "Rare" : "Very Rare";
    }

    // ---------- the game's clock, for the Now button ----------

    /**
     * PokeMMO's clock runs four times as fast as UTC, starting from midnight UTC (checked against the game three
     * times on 2026-11-26). Returns minutes since the game's midnight.
     */
    public static int gameMinutes(long utcMillis) {
        long secondsToday = (utcMillis / 1000) % 86400;
        return (int) ((secondsToday * 4 % 86400) / 60);
    }

    /** Morning 04:00-10:59, Day 11:00-20:59, Night 21:00-03:59 (from pikammo.fr's PokeMMO clock; one source). */
    public static String timeOfDay(int gameMinutes) {
        int h = gameMinutes / 60;
        return h >= 4 && h < 11 ? "Morning" : h >= 11 && h < 21 ? "Day" : "Night";
    }

    /** Seasons follow the real month: January, May, September are Spring, then Summer, Autumn, Winter in turn. */
    public static String seasonOf(long utcMillis) {
        Calendar c = Calendar.getInstance(TimeZone.getTimeZone("UTC"), Locale.US);
        c.setTimeInMillis(utcMillis);
        return SEASONS[c.get(Calendar.MONTH) % 4];
    }

    /** Sets time of day and season to what the game is showing right now. */
    public void now(long utcMillis) {
        time.state.clear();
        season.state.clear();
        time.set(timeOfDay(gameMinutes(utcMillis)), ONLY);
        season.set(seasonOf(utcMillis), ONLY);
    }

    // ---------- saving ----------

    /** "type:Water=1,Bug=2;season:Spring=1;name=pid;markers=1" */
    public String encode() {
        StringBuilder b = new StringBuilder();
        for (Group g : groups) {
            if (g.state.isEmpty()) continue;
            b.append(g.key).append(':');
            List<String> parts = new ArrayList<>();
            for (Map.Entry<String, Integer> e : g.state.entrySet()) parts.add(e.getKey() + "=" + e.getValue());
            b.append(String.join(",", parts)).append(';');
        }
        return b.append("name=").append(name.replace(";", " ")).append(";markers=").append(markers ? 1 : 0).toString();
    }

    public void decode(String saved) {
        clear();
        if (saved == null) return;
        for (String part : saved.split(";")) {
            if (part.startsWith("name=")) { name = part.substring(5); continue; }
            if (part.startsWith("markers=")) { markers = part.endsWith("1"); continue; }
            int colon = part.indexOf(':');
            if (colon < 0) continue;
            for (Group g : groups) {
                if (!g.key.equals(part.substring(0, colon))) continue;
                Set<String> known = new HashSet<>(java.util.Arrays.asList(g.values));
                for (String kv : part.substring(colon + 1).split(",")) {
                    int eq = kv.lastIndexOf('=');
                    if (eq > 0 && known.contains(kv.substring(0, eq))) g.set(kv.substring(0, eq), kv.endsWith("2") ? HIDE : ONLY);
                }
            }
        }
    }
}
