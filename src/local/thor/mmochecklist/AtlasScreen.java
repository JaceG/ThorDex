package local.thor.mmochecklist;

import android.app.AlertDialog;
import android.graphics.BitmapFactory;
import android.text.Editable;
import android.text.TextWatcher;
import android.view.Gravity;
import android.view.View;
import android.view.ViewGroup;
import android.view.inputmethod.EditorInfo;
import android.widget.Button;
import android.widget.EditText;
import android.widget.HorizontalScrollView;
import android.widget.ImageView;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.TextView;

import org.json.JSONArray;
import org.json.JSONObject;

import java.io.ByteArrayOutputStream;
import java.io.InputStream;
import java.text.Normalizer;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Locale;
import java.util.Map;

/**
 * A guide's Atlas, laid out the way its page lays it out: a side panel and the map. The panel lists the region's maps;
 * pick one for its wild Pokémon, items, connections, other maps in the area and its markers. The map shows a whole
 * region (Kanto, the Sevii Islands, Hoenn) or one indoor scene, with the guide's pins in the guide's layers. Search
 * covers map names, wild Pokémon and every marker. Data: atlas/atlas.json, from tools/import_romdocs.py.
 */
public final class AtlasScreen {
    static final int MATCH = ViewGroup.LayoutParams.MATCH_PARENT, WRAP = ViewGroup.LayoutParams.WRAP_CONTENT;
    /** The guide's marker layers: kind, glyph, name. */
    static final String[][] LAYERS = {{"warp", "↗", "Entrances"}, {"item", "●", "Items"}, {"tm", "T", "TMs / HMs"},
            {"indoor", "▣", "Indoor items"}, {"trainer", "♟", "Trainers"}, {"pokemon", "✦", "Pokémon"}, {"building", "⌂", "Gates & passages"}};
    static final Map<String, String> REGION_NAMES = new LinkedHashMap<>();
    static { REGION_NAMES.put("Kanto", "Kanto"); REGION_NAMES.put("Sevii", "Sevii Islands"); REGION_NAMES.put("Hoenn", "Hoenn"); }

    static final class Pin {
        String k, t, d; int x, y, trainer = -1; int[] to; String[][] contents;
        boolean hidden; int flag = -1; // the item finder: a hidden item, and its flag in the game (set once picked up)
        String found; // what the search looks in, normalized once
    }

    static final class AMap {
        int id, w, h, im, part;
        String name, region, roomLabel;
        String[] found; // what the search looks in, normalized once: its title, then each wild Pokémon row
        String place; // PokeMMO: the Hub's own key for the map's place ("Kanto|route 1"): its name alone is ambiguous
        String rom; // the map's number in the game ("group.number", or "number" on Game Boy), for Follow; null if unknown
        int romPart; // a game in several ROMs (Elysium): which one, from 0; its maps' numbers repeat between ROMs
        int[] crop; // how far into the game's map the picture starts, in pixels; null for none
        int[] world, scene, floorPos, annex;
        List<String[]> links = new ArrayList<>(); // direction, name, target map id
        List<Pin> pins = new ArrayList<>();
        List<Object[]> wild = new ArrayList<>();   // method, rows [mon, rate, levels]
        List<Object[]> items = new ArrayList<>();  // name, how, item key, pin index
        boolean inWild;
        List<String> areas = new ArrayList<>(); // the guide's areas this map shows instead of its own name's (a cave's hole)

        /** The encounter places this map shows: its own name, or the guide's areas put on it. */
        List<String> places() { return areas.isEmpty() ? java.util.Collections.singletonList(name) : areas; }

        /** As the guide names a map: "Route 21 · North", or "Cave · part 2". */
        String title() { return name + (roomLabel != null ? " · " + roomLabel : part > 0 ? (name.equals("Day Care Fields") ? " · Section " : " · Part ") + part : ""); }
        String subtitle() { return roomLabel != null ? null : world == null ? "Area map" : "Region map"; } // a room's label is in its title already
    }

    final Base a;
    final Dex dex;
    final LinearLayout root;
    // the rest of the screen is built once atlas.json is read (build); until then only waits for it
    LinearLayout panel, chips;
    EditText search;
    AtlasView map;
    TextView crumb;
    Button overview, back;
    boolean ready; // atlas.json read and the screen built
    boolean dropped; // taken out of its window before it was ready
    final List<Runnable> waiting = new ArrayList<>(); // asked for before it was ready: run once it is
    Button clear; // not final: the search's watcher can fire before the constructor sets it
    final List<AMap> maps = new ArrayList<>();
    final List<AMap> sorted = new ArrayList<>();
    final List<int[]> other = new ArrayList<>();
    boolean pages = true; // no overview (Emerald Rogue's maps): a region lists all of its maps
    final List<String> regions = new ArrayList<>();
    final List<Button> regionButtons = new ArrayList<>();
    JSONArray trainers = new JSONArray();
    final java.util.Set<String> kinds = new java.util.HashSet<>(); // the pin kinds this atlas has: a chip for each
    String region;
    AMap selected;
    final List<Object[]> nav = new ArrayList<>(); // {selected or null, region}: where Back returns to
    final Map<String, List<AMap>> byRom = new java.util.HashMap<>(); // Follow: the game's map numbers (one map per ROM)
    int lastPart; // Follow, in a game in several ROMs: the one you were last seen in
    Button follow; // null when the guide's maps have no numbers (PokeMMO's, a guide built before Follow)
    TextView followNote;
    Follow reader;
    Button finderButton; // the item finder, beside Follow
    ItemFinder finder;
    int flagsAt; // where the game keeps its flags (atlas.json "flagsAt"): hidden items picked up; 0 if unknown
    String[] pics; // PokeMMO's: each picture's file name (atlas.json "pics")
    final List<Object[]> packs = new ArrayList<>(); // PokeMMO's: {first map id, region guide id}, by id (atlas.json "packs")
    Regions.Offer offer; // over the map when its region's pictures aren't downloaded
    ScrollView side; // the panel's scroller: a newly opened map or region starts at its top
    byte[] flags; // as last read
    RogueRun.State run; // Emerald Rogue: the run as Follow last read it (null: none, or no such guide)
    AMap youOn; int youX, youY; // where Follow last saw you

    /**
     * atlas.json is read on a worker: on the UI thread it held the window 0.7 s for PokeMMO's (1,990 maps), 0.45 s for
     * Elysium's and 0.3 s for Emerald Extended Cut's, cold on the Thor (2026-12-09). The screen is built when it's in.
     */
    AtlasScreen(Base a, Dex dex) {
        this.a = a;
        this.dex = dex;
        root = a.vbox();
        TextView loading = GuideEntry.dimmed(a.label("Loading the Atlas…", 15, false, 0));
        loading.setPadding(a.dp(16), a.dp(16), a.dp(16), a.dp(16));
        root.addView(loading);
        // a screen dropped while loading (the top screen switched layout) is never built: built unseen, Follow would run on
        root.addOnAttachStateChangeListener(new View.OnAttachStateChangeListener() {
            public void onViewAttachedToWindow(View v) { dropped = false; }
            public void onViewDetachedFromWindow(View v) { dropped = true; }
        });
        new Thread(() -> {
            String failed = load();
            a.runOnUiThread(() -> {
                if (a.isDestroyed() || dropped) return; // its window was closed or rebuilt meanwhile, or it left it
                if (failed != null) a.toast("Couldn't read this guide's atlas: " + failed);
                root.removeView(loading);
                ready = true; // before build(): it draws the panel through the same methods the waiting callers use
                build();
                for (Runnable r : waiting) r.run();
                waiting.clear();
            });
        }, "Atlas").start();
    }

    void build() {
        String open = Base.prefs.getString(openKey(), ""); // read before showRegion() below saves "nothing open"
        String last = Base.game.builtIn() ? Regions.lastRegion(a) : null; // where the player was, so its maps offer themselves first
        region = regions.contains(last) ? last : regions.isEmpty() ? null : regions.get(0);

        LinearLayout bar = a.hbox();
        bar.setGravity(Gravity.CENTER_VERTICAL);
        bar.setPadding(a.dp(16), a.dp(6), a.dp(8), a.dp(6));
        bar.setBackgroundColor(MainActivity.BAR);
        search = new EditText(a);
        search.setHint("Search the Atlas"); // maps, items and, in a guide, trainers: short, as the bar is narrow
        search.setSingleLine();
        search.setInputType(Base.SEARCH_INPUT);
        // landscape keyboards otherwise go full-screen and hide the app
        search.setImeOptions(EditorInfo.IME_FLAG_NO_EXTRACT_UI | EditorInfo.IME_ACTION_DONE);
        search.addTextChangedListener(new TextWatcher() {
            public void beforeTextChanged(CharSequence s, int i, int j, int k) { }
            public void onTextChanged(CharSequence s, int i, int j, int k) { }
            // a moment after the last key, so typing a word searches once; a newer key drops the waiting search
            public void afterTextChanged(Editable s) { search.removeCallbacks(searchSoon); search.postDelayed(searchSoon, 200); }
        });
        bar.addView(search, new LinearLayout.LayoutParams(0, WRAP, 1));
        clear = a.button("×");
        clear.setVisibility(View.GONE);
        clear.setOnClickListener(v -> search.setText(""));
        bar.addView(clear);
        // the places to go scroll sideways, so a guide with many regions (or Follow) doesn't squeeze them
        HorizontalScrollView placesScroll = new HorizontalScrollView(a);
        placesScroll.setHorizontalScrollBarEnabled(false);
        placesScroll.setHorizontalFadingEdgeEnabled(true); // a fading right edge says there is more
        placesScroll.setFadingEdgeLength(a.dp(24));
        LinearLayout places = a.hbox();
        placesScroll.addView(places);
        if (!byRom.isEmpty()) {
            follow = a.button("Follow");
            follow.setOnClickListener(v -> setFollow(!Base.prefs.getBoolean("follow", false)));
            places.addView(follow);
            finderButton = a.button("Item finder");
            finderButton.setOnClickListener(v -> setFinder(finder == null));
            places.addView(finderButton);
        }
        back = a.button("‹ Back");
        back.setOnClickListener(v -> goBack());
        places.addView(back);
        overview = a.button("Overview");
        overview.setOnClickListener(v -> { remember(); selected = null; showRegion(); });
        places.addView(overview);
        for (String r : regions) {
            Button b = a.button(r);
            b.setOnClickListener(v -> { remember(); selected = null; region = r; showRegion(); });
            regionButtons.add(b);
            places.addView(b);
        }
        bar.addView(placesScroll, new LinearLayout.LayoutParams(0, WRAP, 1.4f));
        a.addPaneButtons(bar, this);
        root.addView(bar);
        followNote = a.label("", 14, false, 0);
        followNote.setPadding(a.dp(16), a.dp(6), a.dp(16), a.dp(6));
        followNote.setBackgroundColor(0xFF3A3326);
        followNote.setTextColor(0xFFFFD08A);
        followNote.setVisibility(View.GONE);
        followNote.setOnClickListener(v -> followHelp());
        root.addView(followNote);

        HorizontalScrollView chipScroll = new HorizontalScrollView(a);
        chips = a.hbox();
        chips.setPadding(a.dp(12), a.dp(6), a.dp(12), a.dp(6));
        chipScroll.addView(chips);
        root.addView(chipScroll);

        LinearLayout body = a.hbox();
        side = new ScrollView(a);
        panel = a.vbox();
        panel.setPadding(a.dp(12), a.dp(4), a.dp(12), a.dp(16));
        side.addView(panel);
        body.addView(side, new LinearLayout.LayoutParams(0, MATCH, 2));
        LinearLayout right = a.vbox();
        crumb = a.label("", 14, true, 0);
        crumb.setTextColor(MainActivity.ACCENT);
        crumb.setPadding(a.dp(10), a.dp(4), a.dp(10), a.dp(4));
        right.addView(crumb);
        map = new AtlasView(a, dex);
        map.pics = pics;
        for (String[] l : LAYERS) map.layers.add(l[0]);
        map.listener = new AtlasView.Listener() {
            public void tappedPin(AMap m, Pin p) { openPin(m, p); }
            public void tappedCluster(List<AtlasView.Placed> ms, List<Pin> ps) { openCluster(ms, ps); }
            public void tappedMap(AMap m) { if (m != selected) { remember(); openMap(m, null); } }
        };
        android.widget.FrameLayout stack = new android.widget.FrameLayout(a);
        stack.addView(map);
        offer = new Regions.Offer(a);
        stack.addView(offer.root);
        right.addView(stack, new LinearLayout.LayoutParams(MATCH, 0, 1));
        body.addView(right, new LinearLayout.LayoutParams(0, MATCH, 3));
        root.addView(body, new LinearLayout.LayoutParams(MATCH, 0, 1));
        drawChips();
        showRegion();
        List<String> keys = new ArrayList<>();
        for (AMap m : maps) keys.add(mapKey(m));
        int reopen = savedIndex(keys, open);
        if (reopen >= 0) openMap(maps.get(reopen), null); // the map open when ThorDex last closed, or Android killed it
        map.shown = on -> {
            if (on == null) { stopReader(); stopFinder(); } // gone for good: its screen was closed
            else {
                if (reader != null) reader.visible = on;
                if (finder != null && !on) finder.steps = -1; // the sticks go back to their own colour while hidden
            }
        };
        if (follow != null) {
            setFollow(Base.prefs.getBoolean("follow", false));
            if (Base.prefs.getBoolean("finder", false)) setFinder(true);
            else a.toggle(finderButton, false);
        }
    }

    // ---------- data ----------

    /** Reads atlas.json, off the UI thread (no views here); null, or what went wrong. */
    String load() {
        String failed = null;
        try (InputStream in = dex.assets.open("atlas/atlas.json")) {
            ByteArrayOutputStream out = new ByteArrayOutputStream();
            byte[] buf = new byte[65536];
            int n;
            while ((n = in.read(buf)) > 0) out.write(buf, 0, n);
            JSONObject j = new JSONObject(out.toString("UTF-8"));
            JSONArray ms = j.getJSONArray("maps");
            for (int i = 0; i < ms.length(); i++) maps.add(parse(ms.getJSONObject(i)));
            trainers = j.optJSONArray("trainers") != null ? j.getJSONArray("trainers") : new JSONArray();
            JSONArray o = j.optJSONArray("other");
            for (int i = 0; o != null && i < o.length(); i++) other.add(new int[]{o.getInt(i)});
            flagsAt = j.optInt("flagsAt", 0);
            JSONArray rs = j.optJSONArray("regions");
            for (int i = 0; rs != null && i < rs.length(); i++) regions.add(rs.getString(i));
            JSONArray ps = j.optJSONArray("pics");
            if (ps != null) { pics = new String[ps.length()]; for (int i = 0; i < pics.length; i++) pics[i] = ps.getString(i); }
            JSONArray ks = j.optJSONArray("packs");
            for (int i = 0; ks != null && i < ks.length(); i++) packs.add(new Object[]{ks.getJSONArray(i).getInt(0), ks.getJSONArray(i).getString(1)});
        } catch (Exception e) {
            failed = String.valueOf(e.getMessage());
        }
        sorted.addAll(maps);
        for (AMap m : maps) for (Pin p : m.pins) kinds.add(p.k);
        for (AMap m : maps) if (m.world != null) pages = false;
        if (!Base.game.builtIn()) // PokeMMO doesn't run in RetroArch: no Follow, whatever its maps carry
            for (AMap m : maps) if (m.rom != null) byRom.computeIfAbsent(m.rom, k -> new ArrayList<>()).add(m);
        sorted.sort((x, y) -> { int c = compareNatural(x.name, y.name); return c != 0 ? c : Integer.compare(x.id, y.id); });
        warmSearch();
        return failed;
    }

    /**
     * The search's texts, normalized on a worker as the Atlas opens (about 0.3 s for PokeMMO's, measured on the Thor), so
     * the first letter typed doesn't wait for them. They're put in place on the UI thread; a search typed sooner makes its own.
     */
    void warmSearch() {
        List<AMap> ms = new ArrayList<>(maps);
        new Thread(() -> {
            String[][] texts = new String[ms.size()][], pinTexts = new String[ms.size()][];
            for (int i = 0; i < ms.size(); i++) {
                texts[i] = searchTexts(ms.get(i));
                pinTexts[i] = new String[ms.get(i).pins.size()];
                for (int k = 0; k < pinTexts[i].length; k++) pinTexts[i][k] = norm(pinText(ms.get(i).pins.get(k)));
            }
            a.runOnUiThread(() -> {
                for (int i = 0; i < ms.size(); i++) {
                    AMap m = ms.get(i);
                    if (m.found == null) m.found = texts[i];
                    for (int k = 0; k < pinTexts[i].length; k++) if (m.pins.get(k).found == null) m.pins.get(k).found = pinTexts[i][k];
                }
            });
        }, "Atlas search").start();
    }

    /** What the search looks in for a map, normalized: its title, then each wild Pokémon row. */
    static String[] searchTexts(AMap m) {
        List<String> f = new ArrayList<>();
        f.add(norm(m.title()));
        for (Object[] w : m.wild) {
            JSONArray rows = (JSONArray) w[1];
            for (int i = 0; i < rows.length(); i++) f.add(norm(rows.optJSONArray(i).optString(0) + " " + w[0]));
        }
        return f.toArray(new String[0]);
    }

    static AMap parse(JSONObject o) throws org.json.JSONException {
        AMap m = new AMap();
        m.id = o.getInt("id"); m.name = o.getString("name"); m.w = o.getInt("w"); m.h = o.getInt("h"); m.im = o.getInt("im");
        m.part = o.optInt("part");
        m.region = o.isNull("region") ? null : o.optString("region", null);
        m.roomLabel = o.has("roomLabel") && !o.isNull("roomLabel") ? o.getString("roomLabel") : null;
        m.world = ints(o.optJSONArray("world"));
        m.scene = ints(o.optJSONArray("scene"));
        m.floorPos = ints(o.optJSONArray("floorPos"));
        m.annex = ints(o.optJSONArray("annex"));
        m.inWild = o.optBoolean("inWild");
        m.place = o.optString("place", null);
        JSONArray rom = o.optJSONArray("rom");
        if (rom != null) {
            m.rom = rom.length() == 1 ? String.valueOf(rom.getInt(0)) : rom.getInt(0) + "." + rom.getInt(1);
            m.romPart = rom.length() > 2 ? rom.getInt(2) : 0;
            m.crop = ints(o.optJSONArray("crop"));
        }
        JSONArray areas = o.optJSONArray("areas"); // [area, sub]
        for (int i = 0; areas != null && i < areas.length(); i++) if (!m.areas.contains(areas.getJSONArray(i).getString(0))) m.areas.add(areas.getJSONArray(i).getString(0));
        JSONArray links = o.optJSONArray("links");
        for (int i = 0; links != null && i < links.length(); i++) {
            JSONArray l = links.getJSONArray(i);
            JSONArray to = l.getJSONArray(2);
            if (to.length() > 0) m.links.add(new String[]{l.getString(0), l.getString(1), String.valueOf(to.getInt(0))});
        }
        JSONArray pins = o.getJSONArray("pins");
        for (int i = 0; i < pins.length(); i++) {
            JSONObject p = pins.getJSONObject(i);
            Pin pin = new Pin();
            pin.k = p.getString("k"); pin.x = p.getInt("x"); pin.y = p.getInt("y"); pin.t = p.optString("t"); pin.d = p.optString("d");
            pin.to = ints(p.optJSONArray("to"));
            pin.trainer = p.optInt("tr", -1);
            pin.flag = p.optInt("f", -1);
            pin.hidden = pin.d.startsWith("Hidden item");
            JSONArray c = p.optJSONArray("c");
            if (c != null && c.length() > 0) {
                pin.contents = new String[c.length()][];
                for (int k = 0; k < c.length(); k++) {
                    pin.contents[k] = new String[]{c.getJSONArray(k).getString(0), c.getJSONArray(k).getString(1)};
                    pin.hidden |= pin.contents[k][0].startsWith("Hidden item");
                }
            }
            m.pins.add(pin);
        }
        JSONArray wild = o.optJSONArray("wild");
        for (int i = 0; wild != null && i < wild.length(); i++) m.wild.add(new Object[]{wild.getJSONArray(i).getString(0), wild.getJSONArray(i).getJSONArray(1)});
        JSONArray items = o.optJSONArray("items");
        for (int i = 0; items != null && i < items.length(); i++) {
            JSONArray it = items.getJSONArray(i);
            m.items.add(new Object[]{it.getString(0), it.getString(1), it.getString(2), it.getInt(3)});
        }
        return m;
    }

    static int[] ints(JSONArray a) {
        if (a == null || a.length() == 0) return null;
        int[] out = new int[a.length()];
        for (int i = 0; i < out.length; i++) out[i] = a.optInt(i);
        return out;
    }

    /** "Route 2" before "Route 11", as the guide sorts its map list. */
    static int compareNatural(String x, String y) {
        java.util.regex.Matcher mx = java.util.regex.Pattern.compile("^(.*?)(\\d+)(.*)$").matcher(x), my = java.util.regex.Pattern.compile("^(.*?)(\\d+)(.*)$").matcher(y);
        if (mx.matches() && my.matches() && mx.group(1).equals(my.group(1))) {
            int c = Long.compare(Long.parseLong(mx.group(2)), Long.parseLong(my.group(2)));
            if (c != 0) return c;
            return mx.group(3).compareToIgnoreCase(my.group(3));
        }
        return x.compareToIgnoreCase(y);
    }

    public static String norm(String s) { return Normalizer.normalize(s, Normalizer.Form.NFD).replaceAll("\\p{M}", "").toLowerCase(Locale.US).trim(); }

    static boolean matches(String text, String q) { return hasAll(norm(text), q.split("\\s+")); }

    /** Does an already normalized text hold every word? */
    public static boolean hasAll(String t, String[] words) {
        for (String w : words) if (!w.isEmpty() && !t.contains(w)) return false;
        return true;
    }

    static String glyph(String kind) { for (String[] l : LAYERS) if (l[0].equals(kind)) return l[1]; return "•"; }

    static String layerName(String kind) { for (String[] l : LAYERS) if (l[0].equals(kind)) return l[2]; return kind; }

    /** The guide's pin colours (its dark theme). */
    static int pinColor(String kind) {
        switch (kind) {
            case "pokemon": return 0xFFF58BA6;
            case "item": return 0xFFFFC27F;
            case "tm": return 0xFFE8AEFF;
            case "trainer": return 0xFFADD7FF;
            case "building": return 0xFFE0C18F;
            default: return 0xFF7AE4C1; // entrances, indoor items
        }
    }

    // ---------- Follow: the map you're on in RetroArch ----------

    void setFollow(boolean on) {
        Base.prefs.edit().putBoolean("follow", on).apply();
        a.toggle(follow, on);
        stopReader();
        map.setYou(null, 0, 0);
        youOn = null;
        if (!on && finder != null) setFinder(false); // the finder needs to know where you are
        followNote.setVisibility(on ? View.VISIBLE : View.GONE);
        if (!on) return;
        followNote.setText("Looking for RetroArch…");
        Map<String, int[]> sizes = new java.util.HashMap<>(); // in 16-px steps, as the game counts your spot
        for (Map.Entry<String, List<AMap>> e : byRom.entrySet()) {
            int w = 0, h = 0;
            for (AMap m : e.getValue()) {
                w = Math.max(w, (m.w + (m.crop == null ? 0 : m.crop[0])) / 16);
                h = Math.max(h, (m.h + (m.crop == null ? 0 : m.crop[1])) / 16);
            }
            sizes.put(e.getKey(), new int[]{w, h});
        }
        reader = new Follow(sizes, Base.game.followAt, flagsAt, new Follow.Listener() {
            public void at(String rom, int x, int y) { followed(rom, x, y); }
            public void state(int state) { followState(state); }
            public void flags(byte[] f) { flags = f; finderNote(); }
            public void extra(byte[][] b) { runRead(Base.game.rogueRun.decode(b[0], b[1])); }
        });
        if (Base.game.rogueRun != null) reader.extra = Base.game.rogueRun.blocks();
        reader.wantFlags = finder != null;
        Thread t = new Thread(reader, "Follow");
        t.setDaemon(true);
        t.start();
    }

    void stopReader() {
        if (reader != null) reader.stop();
        reader = null;
        runRead(null);
    }

    /** Emerald Rogue: a new read of the run; the panel redraws only if what it shows changed. */
    void runRead(RogueRun.State s) {
        String was = run == null ? null : run.sig(), now = s == null ? null : s.sig();
        run = s;
        if (!java.util.Objects.equals(was, now) && selected != null) renderPanel();
    }

    /** "This run": the room you're in (when Follow has you on its map), its wild Pokémon, and the path ahead. */
    void runSection(AMap m) {
        heading("This run");
        for (String[] w : run.wild) {
            Dex.Mon mon = monNamed(w[1]);
            row(w[1], w[0] + " · on this route this run", mon != null ? "›" : "", () -> { if (mon != null) a.openEntry(mon, null); });
        }
        if (run.wild.isEmpty()) panel.addView(GuideEntry.dimmed(a.label("No wild Pokémon in this room.", 14, false, 6)));
        heading("Ahead on the path");
        if (run.ahead.isEmpty()) panel.addView(GuideEntry.dimmed(a.label("Only the boss is left.", 14, false, 6)));
        else panel.addView(GuideEntry.dimmed(a.label("Routes ahead have no wild Pokémon yet: the game picks them as you head in.", 13, false, 6)));
        for (int i = 0; i < run.ahead.size(); i++)
            for (RogueRun.Room r : run.ahead.get(i)) {
                List<AMap> to = r.map == null ? null : byRom.get(r.map);
                AMap target = to == null ? null : to.get(0);
                String step = i == 0 ? "Next" : "Step " + (i + 1);
                boolean same = target != null && target.title().equalsIgnoreCase(r.label); // "Catching contest"
                row(r.label + (target != null && !same ? " · " + target.title() : ""), step + (r.note != null ? " · " + r.note : ""),
                        target != null ? "›" : "", () -> { if (target != null) { remember(); openMap(target, null); } });
            }
    }

    /** The item finder: the stick lights lead you to the hidden items on your map (needs Follow). */
    void setFinder(boolean on) {
        Base.prefs.edit().putBoolean("finder", on).apply();
        a.toggle(finderButton, on);
        stopFinder();
        if (!on) { if (reader != null) reader.wantFlags = false; followNote.setVisibility(View.GONE); return; }
        finder = new ItemFinder(a);
        if (reader == null) setFollow(true);
        reader.wantFlags = true;
        finderNote();
    }

    void stopFinder() {
        if (finder != null) finder.stop();
        finder = null;
    }

    /** The finder's line: how far the nearest hidden item is, and its name only once you're next to it. */
    void finderNote() {
        if (finder == null || youOn == null) return;
        Pin p = finder.update(youOn, youX, youY, flags);
        String note;
        if (p == null) note = flagsAt == 0 ? "No hidden items on this map." : "No hidden items left on this map.";
        else {
            int s = finder.steps;
            note = s <= 1 ? (p.contents != null && p.contents.length == 1 ? p.contents[0][1] : p.t) + " here: face it and press A."
                    : "Hidden item: " + s + " steps " + direction(p.x - youX, p.y - youY) + ".";
        }
        if (p != null && flagsAt == 0) note += " (This guide can't tell which ones you've picked up.)";
        followNote.setText(note);
        followNote.setVisibility(View.VISIBLE);
    }

    static String direction(int dx, int dy) {
        String ns = dy < -8 ? "north" : dy > 8 ? "south" : "", ew = dx < -8 ? "west" : dx > 8 ? "east" : "";
        if (Math.abs(dx) > 3 * Math.abs(dy)) ns = "";
        if (Math.abs(dy) > 3 * Math.abs(dx)) ew = "";
        return ns.isEmpty() || ew.isEmpty() ? ns + ew : ns + "-" + ew;
    }

    void followed(String rom, int x, int y) {
        List<AMap> on = byRom.get(rom);
        if (on == null) return;
        AMap m = on.get(0);
        for (AMap o : on) if (o.romPart == lastPart) m = o;
        if (on.size() == 1) lastPart = m.romPart; // a map only one ROM has says which ROM is running
        int[] spot = {x * 16 + 8, y * 16 + 8}; // the middle of your step, in the map picture's pixels (drawn at 1x)
        if (m.crop != null) { spot[0] -= m.crop[0]; spot[1] -= m.crop[1]; }
        boolean moved = m != youOn;
        youOn = m; // before openMap: its panel shows Emerald Rogue's run only on the map you're on
        youX = spot[0];
        youY = spot[1];
        if (m != selected) openMap(m, spot);
        else if (moved && run != null) renderPanel();
        map.setYou(m, spot[0], spot[1]);
        followNote.setVisibility(View.GONE);
        finderNote();
    }

    void followState(int state) {
        String note = state == Follow.NO_ANSWER ? "RetroArch isn't answering. Tap to see how to set it up."
                : state == Follow.NO_GAME ? "RetroArch is open: start your game in it."
                : state == Follow.LOOKING ? "Finding you in the game…"
                : state == Follow.WALK ? "Walk a few steps so ThorDex can find you." : null;
        if (state != Follow.FOLLOWING) {
            map.setYou(null, 0, 0);
            youOn = null;
            if (finder != null) finder.steps = -1; // the sticks go back to their own colour until it finds you again
        }
        followNote.setText(note == null ? "" : note);
        followNote.setVisibility(note == null ? View.GONE : View.VISIBLE);
    }

    void followHelp() {
        new Base.Look(a)
                .setTitle("Follow your game in RetroArch")
                .setMessage("The Atlas opens the map you're on and shows your spot, as you play.\n\n"
                        + "1. Play in RetroArch Nightly (1.22.2 or newer). RetroArch's normal version doesn't answer other apps yet.\n\n"
                        + "2. In RetroArch: Settings › Network › Network Commands: On.\n\n"
                        + "3. Settings › On-Screen Display › On-Screen Overlay › Display Overlay: Off. Its buttons otherwise cover ThorDex on the small screen.\n\n"
                        + "4. Keep the game on one screen and ThorDex on the other. RetroArch stops answering while something covers it.\n\n"
                        + "Follow works with the Game Boy, Game Boy Color and Game Boy Advance guides that have an Atlas.")
                .setPositiveButton("OK", null)
                .show();
    }

    // ---------- moving around ----------

    void remember() {
        nav.add(new Object[]{selected, region});
        if (nav.size() > 60) nav.remove(0);
    }

    void goBack() {
        if (nav.isEmpty()) return;
        Object[] s = nav.remove(nav.size() - 1);
        region = (String) s[1];
        AMap m = (AMap) s[0];
        if (m == null) { selected = null; showRegion(); } else openMap(m, null);
    }

    /** For Back (between windows' screens; the Atlas's own Back is nav): the map open (by id), or the region. */
    Object[] save() { return ready ? new Object[]{selected == null ? -1 : selected.id, region} : null; }

    void restore(Object[] s) {
        if (!ready) { waiting.add(() -> restore(s)); return; }
        region = (String) s[1];
        int id = (int) s[0];
        if (id < 0 || id >= maps.size()) { selected = null; showRegion(); } else openMap(maps.get(id), null);
    }

    /** Where the open map is kept, per guide, so it comes back after Android kills ThorDex in the background. */
    static String openKey() { return "atlasOpen:" + Base.game.id; }

    /** What finds a map again after its guide is updated: its title and region (its number can move). */
    static String mapKey(AMap m) { return m.title() + "\t" + (m.region == null ? "" : m.region); }

    /**
     * The saved map ("number\ttitle\tregion") among maps given by their keys: by its number if that's still the same
     * map, else the first with its title and region; -1 if none (a guide update removed it) or nothing was saved.
     */
    public static int savedIndex(List<String> keys, String saved) {
        int tab = saved == null ? -1 : saved.indexOf('\t');
        if (tab < 0) return -1;
        String key = saved.substring(tab + 1);
        try {
            int id = Integer.parseInt(saved.substring(0, tab));
            if (id >= 0 && id < keys.size() && keys.get(id).equals(key)) return id;
        } catch (NumberFormatException ignored) { }
        return keys.indexOf(key);
    }

    /** The whole region, nothing selected. */
    void showRegion() {
        if (side != null) side.scrollTo(0, 0);
        List<AtlasView.Placed> ps = new ArrayList<>();
        for (AMap m : maps) if (m.world != null && region != null && region.equals(m.region)) ps.add(new AtlasView.Placed(m, m.world[0], m.world[1]));
        map.show(ps, null, null, false);
        renderPanel();
        syncBar();
        a.atlasPicked(null, null);
    }

    /** One map: on its region's world, or (indoors) alone or with the rest of its scene. */
    void openMap(AMap m, int[] point) {
        if (side != null) side.scrollTo(0, 0);
        selected = m;
        if (m.region != null) region = m.region;
        List<AtlasView.Placed> ps = new ArrayList<>();
        boolean indoors = m.world == null;
        if (m.scene != null) {
            for (int id : m.scene) {
                AMap s = maps.get(id);
                int[] pos = s.floorPos != null ? s.floorPos : s.annex != null ? s.annex : new int[]{0, 0};
                ps.add(new AtlasView.Placed(s, pos[0], pos[1]));
            }
        } else if (indoors) {
            ps.add(new AtlasView.Placed(m, 0, 0));
        } else {
            for (AMap x : maps) if (x.world != null && region.equals(x.region)) ps.add(new AtlasView.Placed(x, x.world[0], x.world[1]));
        }
        map.show(ps, m, point, indoors);
        renderPanel();
        syncBar();
        a.atlasPicked(String.join(" · ", m.places()), placeKey(m));
    }

    /** One of the guide's areas (from a Pokémon's locations): its region map, else its first map. False if it has none. */
    /** Opens a place's map; false if the Atlas has none. Asked before it's ready, it opens later, or runs elsewhere. */
    boolean openArea(String area, Runnable elsewhere) {
        if (!ready) { waiting.add(() -> { if (!openArea(area, null) && elsewhere != null) elsewhere.run(); }); return true; }
        AMap best = null;
        for (AMap m : sorted) if (m.places().contains(area) && (best == null || best.world == null && m.world != null)) best = m;
        if (best == null) return false;
        remember();
        openMap(best, null);
        return true;
    }

    /** An entrance or gate: its destination map, at the spot it leads to. */
    void jump(int[] to) {
        if (to == null || to.length == 0 || to[0] >= maps.size()) return;
        remember();
        openMap(maps.get(to[0]), to.length >= 3 ? new int[]{to[1], to[2]} : null);
    }

    /** The region guide with this map's picture, or null (another game, or the pictures are built in). */
    Regions.Region packOf(AMap m) {
        String id = blockOf(packs, m.id);
        return id == null || !Base.game.builtIn() ? null : Regions.byId(a, id);
    }

    /** PokeMMO: the region a map is in, by its game ("mmo-hoenn" -> "Hoenn"; Sevii's maps are FireRed's: Kanto); null for a guide. */
    String regionName(AMap m) {
        String b = blockOf(packs, m.id);
        return b == null ? null : Character.toUpperCase(b.charAt(4)) + b.substring(5);
    }

    /** PokeMMO: the game a map id comes from, by atlas.json "packs" ({first id, guide id}, by id); null without them. */
    public static String blockOf(List<Object[]> packs, int id) {
        String b = null;
        for (Object[] p : packs) if ((int) p[0] <= id) b = (String) p[1];
        return b;
    }

    /** A region was downloaded or removed: offer it, or show its pictures. */
    void regionsChanged() {
        if (!ready) return; // build() shows them as they are
        syncBar();
        map.invalidate();
    }

    void syncBar() {
        Base.prefs.edit().putString(openKey(), selected == null ? "" : selected.id + "\t" + mapKey(selected)).apply();
        offer.show(selected != null ? packOf(selected) : Regions.of(a, region));
        if (Base.game.builtIn() && region != null) Base.prefs.edit().putString("atlasRegion", region).apply();
        for (int i = 0; i < regionButtons.size(); i++) a.toggle(regionButtons.get(i), selected == null && regions.get(i).equals(region));
        overview.setEnabled(selected != null);
        back.setEnabled(!nav.isEmpty());
        crumb.setText(selected == null ? REGION_NAMES.getOrDefault(region, region == null ? "" : region) : selected.title());
    }

    void drawChips() {
        chips.removeAllViews();
        for (String[] l : LAYERS) {
            if (!kinds.contains(l[0])) continue; // a layer with nothing on it
            boolean on = map.layers.contains(l[0]);
            TextView chip = a.chip(l[1] + " " + l[2], on ? Filters.ONLY : Filters.OFF);
            chip.setOnClickListener(v -> {
                if (!map.layers.remove(l[0])) map.layers.add(l[0]);
                drawChips();
                renderPanel();
                map.invalidate();
            });
            LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(WRAP, WRAP);
            lp.rightMargin = a.dp(6);
            chips.addView(chip, lp);
        }
    }

    // ---------- the side panel ----------

    void renderPanel() {
        if (!ready) return; // a filter change before the Atlas is in: build() renders it
        panel.removeAllViews();
        String q = norm(search.getText().toString());
        if (clear != null) clear.setVisibility(q.isEmpty() ? View.GONE : View.VISIBLE);
        if (!q.isEmpty()) { renderSearch(q); return; }
        if (selected == null) {
            title(REGION_NAMES.getOrDefault(region, region == null ? "Atlas" : region), "Tap a map to see its Pokémon");
            String here = null; // PokeMMO: which game's maps this region is among, so Other areas lists only its own
            for (AMap m : sorted) if ((m.world != null || pages) && region != null && region.equals(m.region)) {
                row(m.title(), pages ? m.subtitle() : null, "›", () -> { remember(); openMap(m, null); }); // every one is a region map: no subtitle
                if (here == null) here = blockOf(packs, m.id);
            }
            List<AMap> others = new ArrayList<>();
            for (int[] id : other) if (here == null || here.equals(blockOf(packs, id[0]))) others.add(maps.get(id[0]));
            if (!others.isEmpty()) {
                heading("Other areas");
                for (AMap m : others) row(m.title(), "Not on the region map", "›", () -> { remember(); openMap(m, null); }); // title: "Underwater · Route 129"
            }
            return;
        }
        AMap m = selected;
        title(m.title(), "Wild Pokémon encounters");
        boolean inRun = run != null && m == youOn && run.here.equals(m.rom);
        if (inRun) runSection(m);
        if (m.place != null) placeTiles(m); // PokeMMO: its own encounters, PokeMMO Hub's rows for the place
        else {
            if (m.wild.isEmpty() && !inRun) panel.addView(GuideEntry.dimmed(a.label("No wild Pokémon here.", 14, false, 6)));
            if (a.listsPlaceMons()) for (Object[] w : m.wild) encounterCard((String) w[0], (JSONArray) w[1]); // tiles beside, in room
            else wildTiles(m);
        }
        if (!m.items.isEmpty()) {
            heading("Items in this area");
            for (Object[] it : m.items) {
                int pin = (int) it[3];
                String key = (String) it[2];
                if (pin >= 0 && pin < m.pins.size()) row((String) it[0], (String) it[1], glyph(m.pins.get(pin).k), () -> goPin(m, m.pins.get(pin)));
                else row((String) it[0], (String) it[1], "↗", () -> openItem(key));
            }
        }
        if (m.inWild && a.hasTab("wild")) {
            heading("Elsewhere in this guide");
            row("Wild Encounters tab", m.name + " · full tables", "↗", () -> a.openArea(m.name));
        }
        boolean warps = false;
        for (Pin p : m.pins) if (p.k.equals("warp")) warps = true;
        if (!m.links.isEmpty() || warps) {
            heading("Connections");
            for (String[] l : m.links) {
                AMap to = maps.get(Integer.parseInt(l[2]));
                row(l[0] + " · " + l[1], to.roomLabel != null ? to.roomLabel : "", "↗", () -> jump(new int[]{to.id}));
            }
            for (Pin p : m.pins) if (p.k.equals("warp")) row(p.t, "Entrance", "↗", () -> goPin(m, p));
        }
        List<AMap> siblings = new ArrayList<>();
        for (AMap s : sorted) if (s.name.equals(m.name) && s != m) siblings.add(s);
        if (!siblings.isEmpty()) {
            heading("Other maps in this area");
            for (AMap s : siblings) row(s.title(), s.subtitle(), "›", () -> { remember(); openMap(s, null); });
        }
        List<Pin> points = new ArrayList<>();
        for (Pin p : m.pins) if (!p.k.equals("warp") && map.layers.contains(p.k)) points.add(p);
        if (!points.isEmpty()) {
            heading("Visible marker layers");
            for (Pin p : points) row(p.t, p.d, glyph(p.k), () -> goPin(m, p));
        }
    }

    /**
     * Rows a search lists per section. A row for every hit froze the window: one letter in PokeMMO's Atlas
     * ("T": 1,783 maps, 6,464 markers) took 2 to 3.7 s per key on the Thor (2026-12-09).
     */
    static final int SHOWN = 50;

    final Runnable searchSoon = this::renderPanel;

    void renderSearch(String q) {
        String[] words = q.split("\\s+");
        List<AMap> areas = new ArrayList<>();
        for (AMap m : sorted) {
            if (m.found == null) m.found = searchTexts(m); // normally ready: warmSearch
            for (String t : m.found) if (hasAll(t, words)) { areas.add(m); break; }
        }
        List<Object[]> hits = new ArrayList<>();
        for (AMap m : sorted) for (Pin p : m.pins) {
            if (p.found == null) p.found = norm(pinText(p));
            if (hasAll(p.found, words)) hits.add(new Object[]{m, p});
        }
        title("Search results", areas.size() + " maps · " + hits.size() + " markers");
        // PokeMMO: a name found in more than one region ("Victory Road · 1F") says which region each row is from
        Map<String, java.util.Set<String>> regionsOf = new java.util.HashMap<>();
        for (AMap m : areas) regionsOf.computeIfAbsent(m.title(), k -> new java.util.HashSet<>()).add(String.valueOf(blockOf(packs, m.id)));
        for (Object[] h : hits) regionsOf.computeIfAbsent(((Pin) h[1]).t, k -> new java.util.HashSet<>()).add(String.valueOf(blockOf(packs, ((AMap) h[0]).id)));
        if (!areas.isEmpty()) {
            heading("Maps");
            for (AMap m : areas.subList(0, Math.min(SHOWN, areas.size()))) {
                String r = regionsOf.get(m.title()).size() > 1 ? regionName(m) : null, sub = m.subtitle();
                row(m.title(), r == null ? sub : sub == null ? r : r + " · " + sub, "›", () -> { remember(); openMap(m, null); });
            }
            more(areas.size());
        }
        if (!hits.isEmpty()) {
            heading("Markers");
            for (Object[] h : hits.subList(0, Math.min(SHOWN, hits.size()))) {
                AMap m = (AMap) h[0];
                Pin p = (Pin) h[1];
                String r = regionsOf.get(p.t).size() > 1 ? regionName(m) : null;
                row(p.t, (r == null ? "" : r + " · ") + m.title() + " · " + (p.contents != null ? joined(p.contents) : layerName(p.k)), glyph(p.k), () -> goPin(m, p));
            }
            more(hits.size());
        }
        if (areas.isEmpty() && hits.isEmpty()) panel.addView(GuideEntry.dimmed(a.label("No matching maps or markers.", 14, false, 8)));
    }

    /** Under a section cut at SHOWN rows: how many it found. */
    void more(int found) {
        if (found > SHOWN) panel.addView(GuideEntry.dimmed(a.label(shownOf(found), 13, false, 4)));
    }

    public static String shownOf(int found) { return String.format(Locale.US, "%d of %,d shown. Type more to narrow it down.", SHOWN, found); }

    /** What a marker's search looks in: its name, what it is, a trainer's team, what is inside. */
    String pinText(Pin p) {
        StringBuilder b = new StringBuilder(p.t).append(' ').append(p.d);
        JSONObject t = p.trainer >= 0 ? trainers.optJSONObject(p.trainer) : null;
        JSONArray mons = t == null ? null : t.optJSONArray("mons");
        for (int i = 0; mons != null && i < mons.length(); i++) b.append(' ').append(mons.optJSONArray(i).optString(0));
        if (p.contents != null) b.append(' ').append(joined(p.contents));
        return b.toString();
    }

    static String joined(String[][] rows) {
        List<String> out = new ArrayList<>();
        for (String[] r : rows) out.add(r[1]);
        return String.join(", ", out);
    }

    void goPin(AMap m, Pin p) {
        map.layers.add(p.k);
        drawChips();
        if (m != selected) remember();
        openMap(m, new int[]{p.x, p.y});
        openPin(m, p);
    }

    /** Several markers at one spot: a list to pick from, as the guide's "N nearby markers". */
    void openCluster(List<AtlasView.Placed> ms, List<Pin> ps) {
        String[] names = new String[ps.size()];
        for (int i = 0; i < names.length; i++) names[i] = glyph(ps.get(i).k) + "  " + ps.get(i).t + "  ·  " + layerName(ps.get(i).k);
        new Base.Look(a).setTitle(ps.size() + " nearby markers")
                .setItems(names, (d, i) -> openPin(ms.get(i).m, ps.get(i)))
                .setNegativeButton("Close", null).show();
    }

    /** A marker: what it is and where, what's inside, a trainer's team, and the way through an entrance. */
    void openPin(AMap m, Pin p) {
        LinearLayout box = a.vbox();
        box.setPadding(a.dp(20), a.dp(8), a.dp(20), a.dp(4));
        box.addView(GuideEntry.dimmed(a.label(m.title() + " · " + p.d, 14, false, 0)));
        if (p.contents != null) for (String[] c : p.contents) {
            LinearLayout r = a.hbox();
            r.setPadding(0, a.dp(4), 0, a.dp(4));
            r.addView(a.label(c[1], 15, false, 0), new LinearLayout.LayoutParams(0, WRAP, 1));
            r.addView(GuideEntry.dimmed(a.label(c[0], 13, false, 0)));
            box.addView(r);
        }
        JSONObject t = p.trainer >= 0 ? trainers.optJSONObject(p.trainer) : null;
        if (t != null) trainerCard(box, t);
        AlertDialog.Builder d = new Base.Look(a).setTitle(p.t).setPositiveButton("OK", null);
        if (p.to != null && p.to.length > 0 && p.to[0] < maps.size()) d.setNeutralButton("Open destination ↗", (x, w) -> jump(p.to));
        ScrollView scroll = new ScrollView(a);
        scroll.addView(box);
        d.setView(scroll).show();
    }

    void trainerCard(LinearLayout box, JSONObject t) {
        LinearLayout card = a.hbox();
        card.setPadding(0, a.dp(8), 0, 0);
        if (!t.isNull("pic") && t.has("pic")) {
            try (InputStream in = dex.assets.open("atlas/p" + t.optInt("pic") + ".png")) {
                ImageView img = new ImageView(a);
                android.graphics.Bitmap b = BitmapFactory.decodeStream(in);
                if (b != null) img.setImageBitmap(android.graphics.Bitmap.createScaledBitmap(b, b.getWidth() * 2, b.getHeight() * 2, false));
                card.addView(img, new LinearLayout.LayoutParams(a.dp(96), a.dp(96)));
            } catch (Exception e) {
                // no portrait
            }
        }
        LinearLayout teams = a.vbox();
        teams.setPadding(a.dp(12), 0, 0, 0);
        JSONArray variants = t.optJSONArray("teams");
        if (variants != null && t.has("axes")) teamPicker(teams, t.optJSONArray("axes"), variants);
        else if (variants != null) for (int i = 0; i < variants.length(); i++) {
            JSONArray v = variants.optJSONArray(i);
            TextView label = a.label(v.optString(0), 13, true, 6);
            label.setTextColor(MainActivity.ACCENT);
            teams.addView(label);
            party(teams, v.optJSONArray(1));
        }
        else party(teams, t.optJSONArray("mons"));
        card.addView(teams, new LinearLayout.LayoutParams(0, WRAP, 1));
        box.addView(card);
    }

    /**
     * Teams that change with your badges (and starter), as the guide shows them: pick on each axis, then the one team
     * whose picks match shows. Nothing is picked at first, so the card asks instead of guessing.
     */
    void teamPicker(LinearLayout into, JSONArray axes, JSONArray variants) {
        int[] sel = new int[axes.length()];
        java.util.Arrays.fill(sel, -1);
        LinearLayout shown = a.vbox();
        Runnable show = () -> {
            shown.removeAllViews();
            List<String> missing = new ArrayList<>();
            for (int i = 0; i < sel.length; i++)
                if (sel[i] < 0) missing.add(axes.optJSONArray(i).optString(0).equals("Badges") ? "badge count" : "starter");
            if (!missing.isEmpty()) {
                TextView hint = a.label("Pick your " + String.join(" and ", missing) + " to see the team", 14, false, 8);
                hint.setAlpha(0.7f);
                shown.addView(hint);
                return;
            }
            for (int i = 0; i < variants.length(); i++) {
                JSONArray v = variants.optJSONArray(i), at = v.optJSONArray(2);
                boolean match = at != null && at.length() == sel.length;
                for (int k = 0; match && k < sel.length; k++) match = at.optInt(k, -2) == sel[k];
                if (!match) continue;
                TextView label = a.label(v.optString(0), 13, true, 8);
                label.setTextColor(MainActivity.ACCENT);
                shown.addView(label);
                party(shown, v.optJSONArray(1));
                return;
            }
        };
        for (int ai = 0; ai < axes.length(); ai++) {
            JSONArray axis = axes.optJSONArray(ai), labels = axis.optJSONArray(1);
            boolean badges = axis.optString(0).equals("Badges");
            TextView head = a.label(axis.optString(0), 13, true, ai == 0 ? 0 : 6);
            head.setTextColor(MainActivity.ACCENT);
            into.addView(head);
            FiltersScreen.Flow row = new FiltersScreen.Flow(a, a.dp(5));
            List<TextView> chips = new ArrayList<>();
            for (int li = 0; li < labels.length(); li++) {
                String l = labels.optString(li);
                TextView chip = a.chip(badges ? l.replaceAll(" badges?$", "") : l, Filters.OFF); // "0", "1"... "7–8"
                chip.setContentDescription(l);
                int axisIndex = ai, pick = li;
                chip.setOnClickListener(x -> {
                    sel[axisIndex] = pick;
                    for (TextView c : chips) a.styleChip(c, c == chip ? Filters.ONLY : Filters.OFF);
                    show.run();
                });
                chips.add(chip);
                row.addView(chip);
            }
            into.addView(row);
        }
        into.addView(shown);
        show.run();
    }

    void party(LinearLayout into, JSONArray mons) {
        for (int i = 0; mons != null && i < mons.length(); i++) {
            JSONArray mon = mons.optJSONArray(i);
            Dex.Mon m = monNamed(mon.optString(0));
            TextView t = a.label((i + 1) + ".  " + mon.optString(0) + " · Lv. " + mon.optString(1), 15, false, 0);
            t.setPadding(0, a.dp(2), 0, a.dp(2));
            if (m != null) { t.setTextColor(MainActivity.ACCENT); t.setOnClickListener(v -> a.openEntry(m, null)); }
            into.addView(t);
        }
    }

    Dex.Mon monNamed(String name) {
        String n = name.toLowerCase(Locale.US).replaceAll("[^a-z0-9]", "");
        for (Dex.Mon m : dex.all()) if (m.name.toLowerCase(Locale.US).replaceAll("[^a-z0-9]", "").equals(n)) return m;
        return null;
    }

    void openItem(String key) {
        for (Dex.Item it : dex.items()) if (key.equals(it.key)) { ItemsScreen.show(a, dex, it); return; }
    }

    /** The map's wild Pokémon as tiles, one per Pokémon with its ways collapsed (PokeMMO's Map panel's list); a
     *  method naming a Pokémon this guide's Pokédex doesn't have keeps the guide's table. */
    /** The encounter places a map shows, as Dex keys: PokeMMO's map names its own; a guide's by name. */
    String placeKey(AMap m) {
        if (m.place != null) return m.place;
        String key = null;
        for (String p : m.places()) {
            String k = dex.placeKeyFor(p);
            if (k != null) key = key == null ? k : key + Dex.PLACES + k;
        }
        return key;
    }

    /** PokeMMO: the place's encounters after the filters, as its Map tab lists them (Hunt lists them beside). */
    void placeTiles(AMap m) {
        List<Dex.Row> rows = dex.rowsAt(m.place, a.filters);
        if (rows.isEmpty()) {
            panel.addView(GuideEntry.dimmed(a.label(a.filters.activeCount() > 0 ? "Nothing here matches your filters." : "No wild Pokémon here.", 14, false, 6)));
            return;
        }
        if (a.listsPlaceMons()) return;
        panel.addView(GuideEntry.dimmed(a.label("Morning · Day · Night", 13, false, 6)));
        MonGroups groups = new MonGroups(a, dex, new String[]{"Morning", "Day", "Night"}, true);
        LinearLayout box = a.vbox();
        groups.registerDataSetObserver(new android.database.DataSetObserver() { // a toggle opened or closed a Pokémon
            @Override public void onChanged() {
                box.removeAllViews();
                for (int i = 0; i < groups.getCount(); i++) {
                    View v = groups.getView(i, null, box);
                    Dex.Mon mon = groups.mon(i);
                    v.setOnClickListener(x -> a.openEntry(mon, m.place));
                    LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(MATCH, WRAP);
                    lp.topMargin = a.dp(5);
                    box.addView(v, lp);
                }
            }
        });
        groups.set(rows);
        box.setTag(groups); // so a tick redraws it (Base.redrawCaught)
        panel.addView(box);
    }

    void wildTiles(AMap m) {
        List<Dex.Row> rows = new ArrayList<>();
        for (Object[] w : m.wild) {
            JSONArray t = (JSONArray) w[1];
            boolean known = true;
            for (int i = 0; i < t.length(); i++) if (monNamed(t.optJSONArray(i).optString(0)) == null) known = false;
            if (!known) { encounterCard((String) w[0], t); continue; }
            for (int i = 0; i < t.length(); i++) {
                JSONArray e = t.optJSONArray(i);
                Dex.Row r = new Dex.Row();
                r.mon = monNamed(e.optString(0)).id;
                r.method = (String) w[0];
                r.season = "Any";
                r.day = GuideEntry.trim(e.optDouble(1)) + "%"; // "Chance": a map's table has one rate
                String[] lv = e.optString(2).split("[-–]");
                r.min = level(lv[0]);
                r.max = level(lv[lv.length - 1]);
                rows.add(r);
            }
        }
        if (rows.isEmpty()) return;
        MonGroups groups = new MonGroups(a, dex, new String[]{"Chance"}, true);
        LinearLayout box = a.vbox();
        groups.registerDataSetObserver(new android.database.DataSetObserver() { // a toggle opened or closed a Pokémon
            @Override public void onChanged() {
                box.removeAllViews();
                for (int i = 0; i < groups.getCount(); i++) {
                    View v = groups.getView(i, null, box);
                    Dex.Mon mon = groups.mon(i);
                    v.setOnClickListener(x -> a.openEntry(mon, null));
                    LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(MATCH, WRAP);
                    lp.topMargin = a.dp(5);
                    box.addView(v, lp);
                }
            }
        });
        groups.set(rows);
        box.setTag(groups); // so a tick redraws it (Base.redrawCaught)
        panel.addView(box);
    }

    static int level(String s) {
        try { return Integer.parseInt(s.trim()); } catch (NumberFormatException e) { return 0; }
    }

    void encounterCard(String method, JSONArray rows) {
        TextView h = a.label(method, 15, true, 10);
        h.setTextColor(DexScreen.WHITE);
        panel.addView(h);
        // Hunt's pane is about 166dp wide: three columns break inside their words there, so each Pokémon takes two lines
        boolean narrow = a instanceof TopActivity;
        float[] w = {3f, 1.4f, 1.2f};
        if (!narrow) panel.addView(headRow(w, "Pokémon", "Lv.", "Chance"));
        for (int i = 0; i < rows.length(); i++) {
            JSONArray r = rows.optJSONArray(i);
            LinearLayout line = narrow ? a.vbox() : a.hbox();
            line.setPadding(a.dp(8), a.dp(4), a.dp(8), a.dp(4));
            line.setBackground(new DexScreen.RowRule(a.dp(8), a.dp(1)));
            TextView mon = a.label(r.optString(0), 15, false, 0);
            Dex.Mon m = monNamed(r.optString(0));
            if (m != null) { mon.setTextColor(MainActivity.ACCENT); mon.setOnClickListener(v -> a.openEntry(m, null)); }
            String lv = r.optString(2), chance = GuideEntry.trim(r.optDouble(1)) + "%";
            if (narrow) {
                line.addView(mon);
                line.addView(GuideEntry.dimmed(a.label("Lv. " + lv + " · " + chance, 13, false, 0)));
            } else {
                line.addView(mon, new LinearLayout.LayoutParams(0, WRAP, w[0]));
                line.addView(a.label(lv, 15, false, 0), new LinearLayout.LayoutParams(0, WRAP, w[1]));
                line.addView(a.label(chance, 15, false, 0), new LinearLayout.LayoutParams(0, WRAP, w[2]));
            }
            panel.addView(line);
        }
    }

    LinearLayout headRow(float[] w, String... cells) {
        LinearLayout r = a.hbox();
        r.setPadding(a.dp(8), a.dp(4), a.dp(8), a.dp(2));
        for (int i = 0; i < cells.length; i++) {
            TextView t = a.label(cells[i], 12, true, 0);
            t.setAlpha(0.7f);
            r.addView(t, new LinearLayout.LayoutParams(0, WRAP, w[i]));
        }
        return r;
    }

    void title(String t, String sub) {
        TextView h = a.label(t, 20, true, 8);
        h.setTextColor(DexScreen.WHITE);
        panel.addView(h);
        panel.addView(GuideEntry.dimmed(a.label(sub, 13, false, 0)));
    }

    void heading(String t) {
        TextView h = a.label(t.toUpperCase(Locale.US), 13, true, 14);
        h.setTextColor(MainActivity.ACCENT);
        panel.addView(h);
    }

    void row(String title, String sub, String arrow, Runnable tap) {
        LinearLayout r = a.hbox();
        r.setGravity(Gravity.CENTER_VERTICAL);
        r.setPadding(a.dp(10), a.dp(7), a.dp(10), a.dp(7));
        r.setBackground(a.rounded(DexScreen.TILE, 4));
        LinearLayout text = a.vbox();
        TextView t = a.label(title, 15, true, 0);
        t.setTextColor(DexScreen.WHITE);
        text.addView(t);
        if (sub != null && !sub.isEmpty()) text.addView(GuideEntry.dimmed(a.label(sub, 13, false, 0)));
        r.addView(text, new LinearLayout.LayoutParams(0, WRAP, 1));
        TextView g = a.label(arrow, 16, true, 0);
        g.setTextColor(MainActivity.ACCENT);
        r.addView(g);
        r.setOnClickListener(v -> tap.run());
        LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(MATCH, WRAP);
        lp.topMargin = a.dp(4);
        panel.addView(r, lp);
    }
}
