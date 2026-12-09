package local.thor.mmochecklist;

import android.app.AlertDialog;
import android.graphics.drawable.GradientDrawable;
import android.view.Gravity;
import android.view.View;
import android.view.ViewGroup;
import android.widget.Button;
import android.widget.FrameLayout;
import android.widget.ImageView;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.TextView;

import org.json.JSONArray;
import org.json.JSONObject;

import java.util.ArrayList;
import java.util.HashSet;
import java.util.List;
import java.util.Locale;
import java.util.Set;

/**
 * A Pokédex entry the way a ROMDocs guide shows it: sprites (and shiny), the species facts, base stats, EV yield,
 * abilities, breeding and training, the evolution chain, moves by how they're learned, and where to find it.
 * DexScreen uses it for guides imported with full entries (Dex.hasInfo()).
 */
final class GuideEntry {
    static final int MATCH = ViewGroup.LayoutParams.MATCH_PARENT, WRAP = ViewGroup.LayoutParams.WRAP_CONTENT;
    static final String[] STAT_NAMES = {"HP", "Attack", "Defense", "Sp. Atk", "Sp. Def", "Speed"};
    static final String[] MOVE_TABS = {"Level up", "TM / HM", "Egg", "Tutor"};
    static boolean shiny;  // the star: shiny sprites, kept while stepping through entries
    static int movesTab;   // which list of moves is showing, kept the same way

    final Base a;
    final Dex dex;
    final DexScreen screen;
    ScrollView scroll;

    GuideEntry(Base a, Dex dex, DexScreen screen) { this.a = a; this.dex = dex; this.screen = screen; }

    View view(Dex.Mon m) {
        JSONObject in = dex.info(m);
        scroll = new ScrollView(a);
        LinearLayout col = a.vbox();
        col.setPadding(a.dp(12), a.dp(8), a.dp(12), a.dp(16));
        scroll.addView(col);

        // ---- head: sprites, name, category, types, flavor text, facts ----
        LinearLayout head = a.hbox();
        head.setGravity(Gravity.CENTER_VERTICAL);
        LinearLayout sprites = a.hbox();
        sprites.setGravity(Gravity.CENTER);
        sprites.setPadding(a.dp(6), a.dp(6), a.dp(6), a.dp(6));
        sprites.setBackground(a.rounded(DexScreen.TILE, 6));
        boolean hasShiny = dex.sprite(m, "s") != null;  // Gen 1 guides (Yellow Legacy) have no shinies
        for (String side : new String[]{"", "b"}) {
            LinearLayout one = a.vbox();
            one.setGravity(Gravity.CENTER_HORIZONTAL);
            ImageView img = new ImageView(a);
            img.setImageBitmap(dex.sprite(m, side + (shiny && hasShiny ? "s" : "")));
            one.addView(img, new LinearLayout.LayoutParams(a.dp(80), a.dp(80)));
            one.addView(dim(a.label(side.isEmpty() ? "Front" : "Back", 12, false, 0)));
            sprites.addView(one);
        }
        Button star = a.button(shiny ? "★ Shiny" : "☆ Shiny");
        a.toggle(star, shiny);
        star.setOnClickListener(v -> { shiny = !shiny; screen.openEntry(screen.open); });
        LinearLayout left = a.vbox();
        left.setGravity(Gravity.CENTER_HORIZONTAL);
        left.addView(sprites);
        if (hasShiny) left.addView(star);
        LinearLayout.LayoutParams under = new LinearLayout.LayoutParams(LinearLayout.LayoutParams.WRAP_CONTENT, LinearLayout.LayoutParams.WRAP_CONTENT);
        under.topMargin = a.dp(6);
        left.addView(a.caughtChip(m), under);
        head.addView(left);

        LinearLayout titles = a.vbox();
        titles.setPadding(a.dp(14), 0, 0, 0);
        int rn = in.optInt("rn"); // a regional number, where the guide has one: "Johto #012 · National #152", as its page writes it
        TextView number = a.label(((rn > 0 ? Base.game.region + " " + Dex.number(rn) + " · " : "") + "National " + Dex.number(m.num)).toUpperCase(Locale.US), 12, true, 0);
        number.setTextColor(MainActivity.ACCENT);
        titles.addView(number);
        TextView name = a.label(m.name, 26, true, 0);
        name.setTextColor(DexScreen.WHITE);
        titles.addView(name);
        String cat = in.optString("cat");
        if (!cat.isEmpty()) titles.addView(dim(a.label(cat + " Pokémon", 14, false, 0)));
        LinearLayout types = a.hbox();
        types.setPadding(0, a.dp(4), 0, a.dp(4));
        screen.fillTypes(types, m);
        titles.addView(types);
        String tx = in.optString("tx");
        if (!tx.isEmpty()) titles.addView(a.label(tx, 14, false, 0));
        head.addView(titles, new LinearLayout.LayoutParams(0, WRAP, 1));
        col.addView(head);

        LinearLayout facts = a.hbox();
        facts.setPadding(0, a.dp(8), 0, 0);
        if (in.has("h")) fact(facts, "Height", trim(in.optInt("h") / 10.0) + " m");
        if (in.has("w")) fact(facts, "Weight", trim(in.optInt("w") / 10.0) + " kg");
        if (!in.optString("co").isEmpty()) fact(facts, "Body color", in.optString("co"));
        fact(facts, "Catch rate", m.catchRate > 0 ? String.valueOf(m.catchRate) : "—");
        col.addView(facts);
        if (in.optInt("bs") == 1) col.addView(dim(a.label("Pokédex text, height and weight are the base form's.", 13, false, 6)));

        // ---- base stats, EV yield, abilities ----
        if (m.stats != null) {
            col.addView(title("BASE STATS"));
            JSONArray st = in.optJSONArray("st"); // the original game's stats: the guide marks what this hack changed
            int[] was = new int[m.stats.length];
            boolean changed = false, ups = false, downs = false;
            for (int i = 0; i < was.length; i++) {
                was[i] = st != null && i < st.length() ? st.optInt(i, m.stats[i]) : m.stats[i];
                changed |= was[i] != m.stats[i]; ups |= m.stats[i] > was[i]; downs |= m.stats[i] < was[i];
            }
            int wasTotal = 0;
            for (int i = 0; i < m.stats.length && i < STAT_NAMES.length; i++) {
                col.addView(statBar(STAT_NAMES[i], m.stats[i], was[i]));
                wasTotal += was[i];
            }
            LinearLayout total = a.hbox();
            total.addView(a.label("Total", 15, true, 0), new LinearLayout.LayoutParams(a.dp(80), WRAP));
            total.addView(a.label(String.valueOf(m.total()), 15, true, 0), new LinearLayout.LayoutParams(0, WRAP, 1));
            total.addView(delta(m.total() - wasTotal));
            col.addView(total);
            if (changed) {
                TextView note = a.label((ups ? "▲ " : "") + (downs ? "▼ " : "") + "Changed for this hack", 13, false, 4);
                note.setTextColor(ups && !downs ? UP : downs && !ups ? DOWN : DexScreen.WHITE);
                col.addView(dim(note));
            }
        }
        String ev = evText(m.ev);
        if (!ev.isEmpty()) {
            col.addView(title("EV YIELD"));
            col.addView(a.label(ev, 15, false, 0));
        }
        JSONArray ab = in.optJSONArray("ab");
        if (ab != null && ab.length() > 0) {
            col.addView(title("ABILITIES"));
            for (int i = 0; i < ab.length(); i++) {
                JSONArray one = ab.optJSONArray(i);
                if (one == null) continue;
                LinearLayout row = a.hbox();
                row.setPadding(0, a.dp(3), 0, a.dp(3));
                TextView n = a.label(one.optString(0), 15, true, 0);
                n.setTextColor(DexScreen.WHITE);
                row.addView(n);
                if (one.optInt(2) == 1) {
                    TextView hidden = a.label("Hidden", 11, true, 0);
                    hidden.setTextColor(MainActivity.BAR);
                    hidden.setBackground(a.rounded(MainActivity.ACCENT, 3));
                    hidden.setPadding(a.dp(6), a.dp(1), a.dp(6), a.dp(1));
                    LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(WRAP, WRAP);
                    lp.leftMargin = a.dp(6);
                    row.addView(hidden, lp);
                }
                TextView d = dim(a.label(one.optString(1), 14, false, 0));
                d.setGravity(Gravity.END);
                row.addView(d, new LinearLayout.LayoutParams(0, WRAP, 1));
                col.addView(row);
            }
        }

        // ---- breeding and training ----
        col.addView(title("BREEDING AND TRAINING"));
        JSONArray eg = in.optJSONArray("eg");
        List<String> groups = new ArrayList<>();
        if (eg != null) for (int i = 0; i < eg.length(); i++) groups.add(eg.optString(i));
        pair(col, "Egg groups", groups.isEmpty() ? "—" : String.join(", ", groups));
        pair(col, "Gender", gender(in.optJSONObject("g")));
        if (in.has("cy")) pair(col, "Egg cycles", String.valueOf(in.optInt("cy")));
        if (in.has("gr")) pair(col, "Growth rate", in.optString("gr"));
        if (in.has("fr")) pair(col, "Base friendship", String.valueOf(in.optInt("fr")));
        if (in.has("ex")) pair(col, "Base exp", String.valueOf(in.optInt("ex")));
        JSONArray held = in.optJSONArray("hi"); // [item, percent, note]
        for (int i = 0; held != null && i < held.length(); i++) {
            JSONArray h = held.optJSONArray(i);
            if (h == null) continue;
            String note = h.optString(2);
            pair(col, i == 0 ? "Wild held item" : "", h.optString(0) + " · " + h.optInt(1) + "%" + (note.isEmpty() ? "" : "\n" + note));
            Dex.Item item = null;
            for (Dex.Item it : dex.items()) if (it.name.equals(h.optString(0))) item = it;
            Dex.Item open = item;
            if (open != null) {
                View row = col.getChildAt(col.getChildCount() - 1);
                ((TextView) ((LinearLayout) row).getChildAt(1)).setTextColor(MainActivity.ACCENT);
                row.setOnClickListener(v -> ItemsScreen.show(a, dex, open));
            }
        }

        // ---- evolution ----
        List<Dex.Evo> chain = chain(m);
        if (!chain.isEmpty()) {
            col.addView(title("EVOLUTION"));
            for (Dex.Evo e : chain) col.addView(evoRow(e, m));
        }

        // ---- moves ----
        String[] lists = {"lv", "tm", "eggm", "tu"}, news = {"nl", "nt", "ne", "nu"};
        col.addView(title("MOVES"));
        LinearLayout tabs = a.hbox();
        for (int t = 0; t < MOVE_TABS.length; t++) {
            JSONArray list = in.optJSONArray(lists[t]);
            int count = list == null ? 0 : list.length();
            Button b = a.button(MOVE_TABS[t] + " (" + count + ")");
            a.toggle(b, t == movesTab);
            int which = t;
            b.setOnClickListener(v -> { movesTab = which; screen.openEntry(screen.open); });
            b.setEnabled(count > 0);
            tabs.addView(b);
        }
        col.addView(tabs);
        col.addView(moves(in.optJSONArray(lists[movesTab]), in.optJSONArray(news[movesTab]), movesTab));
        if (in.optJSONArray(news[movesTab]) != null && in.optJSONArray(news[movesTab]).length() > 0)
            col.addView(dim(a.label("Tap a move for what it does. NEW marks a move this Pokémon does not learn in the base game.", 13, false, 4)));
        else col.addView(dim(a.label("Tap a move for what it does.", 13, false, 4)));

        if (m.catchRate > 0) {
            col.addView(title("CATCH ODDS"));
            col.addView(screen.catchRates(m));
        }

        col.addView(title("WHERE TO FIND IT"));
        places(col, m, in);
        return scroll;
    }

    /** Where to find it on its own, scrolling: Compare's right half. */
    View places(Dex.Mon m) {
        scroll = new ScrollView(a);
        LinearLayout col = a.vbox();
        col.setPadding(a.dp(12), a.dp(8), a.dp(12), a.dp(16));
        scroll.addView(col);
        places(col, m, dex.info(m));
        return scroll;
    }

    void places(LinearLayout col, Dex.Mon m, JSONObject in) {
        String roam = in.optString("roam"); // a roaming Pokémon: when, as the guide puts it
        if (!roam.isEmpty()) col.addView(a.label(roam, 15, false, 0));
        List<Dex.Row> rows = dex.rowsFor(m, a.filters);
        if (rows.isEmpty() && !roam.isEmpty()) col.addView(new View(a)); // the note already says where
        else if (rows.isEmpty()) col.addView(dim(a.label(a.filters.activeCount() > 0 ? "Nothing matches your filters." : "Not found in the wild.", 15, false, 0)));
        else {
            String[] times = columns();
            float[] w = new float[3 + times.length];
            w[0] = 3f; w[1] = 2.2f; w[2] = 1.1f;
            for (int i = 3; i < w.length; i++) w[i] = 1.2f;
            String[] heads = new String[w.length], cells = new String[w.length];
            heads[0] = "Area"; heads[1] = "Method"; heads[2] = "Lv.";
            System.arraycopy(times, 0, heads, 3, times.length);
            col.addView(screen.row(w, true, heads));
            for (Dex.Row r : rows) {
                cells[0] = r.place; cells[1] = r.methodLabel(); cells[2] = Dex.levels(r.min, r.max);
                for (int i = 0; i < times.length; i++) cells[3 + i] = r.at(times[i]);
                LinearLayout line = screen.row(w, false, cells);
                ((DexScreen.RowRule) line.getBackground()).tinted = Dex.inPlaces(screen.focusKey, r.locKey);
                TextView place = (TextView) line.getChildAt(0); // a link, as PokeMMO's location rows are
                place.setText(r.place + "\u00A0›");
                place.setTextColor(MainActivity.ACCENT);
                line.setOnClickListener(v -> a.openArea(r.area));
                LinearLayout box = a.vbox();
                box.addView(line);
                String extra = (r.note != null ? r.note : "") + (r.needs != null ? (r.note != null ? " · " : "") + "needs " + r.needs : "");
                if (!extra.isEmpty()) {
                    TextView t = dim(a.label(extra, 13, false, 0));
                    t.setPadding(a.dp(12), 0, a.dp(12), a.dp(6));
                    box.addView(t);
                }
                col.addView(box);
            }
            col.addView(dim(a.label(a.areaOpensMap() ? "Tap a row for that area's map." : "Tap a row for that area in Wild Encounters.", 13, false, 4)));
        }
    }

    // ---------- pieces ----------

    LinearLayout moves(JSONArray list, JSONArray newOnes, int tab) {
        LinearLayout box = a.vbox();
        if (list == null || list.length() == 0) { box.addView(dim(a.label("None.", 14, false, 4))); return box; }
        Set<String> fresh = new HashSet<>();
        if (newOnes != null) for (int i = 0; i < newOnes.length(); i++) fresh.add(newOnes.optString(i));
        float[] w = {1f, 3f, 1.6f, 1.5f, 1.2f, 1.1f, 0.9f};
        box.addView(screen.row(w, true, tab == 0 ? "Lv." : tab == 1 ? "TM" : "", "Move", "Type", "Kind", "Power", "Acc.", "PP"));
        for (int i = 0; i < list.length(); i++) {
            Object e = list.opt(i);
            String when = "", key;
            if (e instanceof JSONArray) { when = ((JSONArray) e).optString(0); key = ((JSONArray) e).optString(1); }
            else key = String.valueOf(e);
            Dex.Move mv = dex.move(key);
            if (mv == null) continue;
            String name = mv.name + (fresh.contains(key) ? "  NEW" : "");
            LinearLayout r = screen.row(w, false, when, name, cap(mv.type), kind(mv.kind), mv.power, mv.accuracy, String.valueOf(mv.pp));
            TextView type = (TextView) r.getChildAt(2);
            type.setTextColor(typeText(mv.type));
            r.setOnClickListener(v -> showMove(a, mv));
            box.addView(r);
        }
        return box;
    }

    /** Every evolution step in this Pokémon's family, from its first stage. */
    List<Dex.Evo> chain(Dex.Mon m) {
        List<Dex.Evo> all = dex.evolutions();
        int root = m.id;
        for (int guard = 0; guard < 10; guard++) {
            Integer parent = null;
            for (Dex.Evo e : all) if (e.to == root) { parent = e.from; break; }
            if (parent == null) break;
            root = parent;
        }
        List<Dex.Evo> out = new ArrayList<>();
        List<Integer> todo = new ArrayList<>();
        todo.add(root);
        for (int i = 0; i < todo.size() && i < 30; i++)
            for (Dex.Evo e : all) if (e.from == todo.get(i)) { out.add(e); if (!todo.contains(e.to)) todo.add(e.to); }
        return out;
    }

    View evoRow(Dex.Evo e, Dex.Mon current) {
        LinearLayout row = a.hbox();
        row.setGravity(Gravity.CENTER_VERTICAL);
        row.setPadding(0, a.dp(3), 0, a.dp(3));
        row.addView(evoMon(dex.mon(e.from), current));
        TextView how = a.label("→  " + e.how + (e.mega ? " (Mega)" : "") + "  →", 14, false, 0);
        how.setPadding(a.dp(10), 0, a.dp(10), 0);
        how.setAlpha(0.8f);
        row.addView(how);
        row.addView(evoMon(dex.mon(e.to), current));
        return row;
    }

    View evoMon(Dex.Mon m, Dex.Mon current) {
        LinearLayout box = a.hbox();
        box.setGravity(Gravity.CENTER_VERTICAL);
        box.setPadding(a.dp(4), a.dp(2), a.dp(8), a.dp(2));
        GradientDrawable bg = a.rounded(m == current ? MainActivity.PICKED : DexScreen.TILE, 4);
        if (m == current) bg.setStroke(a.dp(2), MainActivity.ACCENT);
        box.setBackground(bg);
        ImageView img = new ImageView(a);
        img.setImageBitmap(dex.sprite(m));
        box.addView(img, new LinearLayout.LayoutParams(a.dp(36), a.dp(36)));
        TextView t = a.label(m.name + "  " + Dex.number(m.num), 14, true, 0);
        t.setTextColor(DexScreen.WHITE);
        box.addView(t);
        if (m != current) box.setOnClickListener(v -> screen.openMon(m, null));
        return box;
    }

    static final int UP = 0xFF66BB6A, DOWN = 0xFFEF5350;

    /** "+10" in green or "−5" in red; empty when unchanged. */
    TextView delta(int d) {
        TextView t = a.label(d == 0 ? "" : (d > 0 ? "+" : "−") + Math.abs(d), 14, true, 0);
        t.setTextColor(d > 0 ? UP : DOWN);
        t.setGravity(Gravity.END);
        t.setMinWidth(a.dp(44));
        return t;
    }

    /** A stat bar; what this hack added shows green past the original value, what it took away red. */
    View statBar(String label, int value, int was) {
        LinearLayout row = a.hbox();
        row.setGravity(Gravity.CENTER_VERTICAL);
        row.setPadding(0, a.dp(2), 0, a.dp(2));
        row.addView(a.label(label, 15, false, 0), new LinearLayout.LayoutParams(a.dp(80), WRAP));
        TextView v = a.label(String.valueOf(value), 15, true, 0);
        v.setTextColor(DexScreen.WHITE);
        row.addView(v, new LinearLayout.LayoutParams(a.dp(40), WRAP));
        FrameLayout track = new FrameLayout(a);
        track.setBackground(a.rounded(DexScreen.TILE, 4));
        View fill = new View(a);
        fill.setBackground(a.rounded(MainActivity.ACCENT, 4));
        LinearLayout bar = a.hbox(); // the fill's share of the track is the stat out of 255
        int base = Math.min(value, was), d = value - was;
        bar.addView(fill, new LinearLayout.LayoutParams(0, MATCH, Math.max(1, base)));
        if (d != 0) {
            View change = new View(a);
            change.setBackgroundColor(d > 0 ? UP : DOWN);
            bar.addView(change, new LinearLayout.LayoutParams(0, MATCH, Math.abs(d)));
        }
        bar.addView(new View(a), new LinearLayout.LayoutParams(0, MATCH, Math.max(0, 255 - Math.max(value, was))));
        track.addView(bar, new FrameLayout.LayoutParams(MATCH, MATCH));
        row.addView(track, new LinearLayout.LayoutParams(0, a.dp(10), 1));
        row.addView(delta(d));
        return row;
    }

    void fact(LinearLayout facts, String label, String value) {
        LinearLayout box = a.vbox();
        box.setPadding(a.dp(10), a.dp(6), a.dp(10), a.dp(6));
        box.setBackground(a.rounded(DexScreen.TILE, 4));
        box.addView(dim(a.label(label.toUpperCase(Locale.US), 11, true, 0)));
        TextView v = a.label(value, 15, false, 0);
        v.setTextColor(DexScreen.WHITE);
        box.addView(v);
        LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(0, WRAP, 1);
        lp.rightMargin = a.dp(6);
        facts.addView(box, lp);
    }

    void pair(LinearLayout col, String label, String value) {
        LinearLayout row = a.hbox();
        row.setPadding(0, a.dp(2), 0, a.dp(2));
        row.addView(dim(a.label(label, 15, false, 0)), new LinearLayout.LayoutParams(a.dp(150), WRAP));
        row.addView(a.label(value, 15, false, 0), new LinearLayout.LayoutParams(0, WRAP, 1));
        col.addView(row);
    }

    TextView title(String s) {
        TextView t = a.label(s, 15, true, 16);
        t.setTextColor(MainActivity.ACCENT);
        return t;
    }

    TextView dim(TextView t) { t.setAlpha(0.6f); return t; }

    static TextView dimmed(TextView t) { t.setAlpha(0.6f); return t; }

    /** What a move does, from the guide's move list. */
    static void showMove(Base a, Dex.Move mv) {
        new AlertDialog.Builder(a).setTitle(mv.name)
                .setMessage(mv.description + (mv.effect == null || mv.effect.isEmpty() ? "" : "\n\n" + mv.effect))
                .setPositiveButton("OK", null).show();
    }

    /** The time-of-day columns this guide shows: its own times, or one Chance column when it has none. */
    static String[] columns() {
        return Base.game.builtIn() ? new String[]{"Morning", "Day", "Night"} : Base.game.times.length > 0 ? Base.game.times : new String[]{"Chance"};
    }

    /** "+1 HP, +2 Spe" in the guide's short stat names. */
    static String evText(int[] ev) {
        if (ev == null) return "";
        List<String> out = new ArrayList<>();
        for (int i = 0; i < ev.length && i < Filters.EVS.length; i++) if (ev[i] > 0) out.add("+" + ev[i] + " " + Filters.EVS[i]);
        return String.join(", ", out);
    }

    /** The guide's {"f": percent female} or {"none": true}. */
    static String gender(JSONObject g) {
        if (g == null) return "—";
        if (g.optBoolean("none")) return "Genderless";
        double f = g.optDouble("f", -1);
        if (f < 0) return "—";
        if (f == 0) return "100% male";
        if (f == 100) return "100% female";
        return trim(100 - f) + "% male, " + trim(f) + "% female";
    }

    /** A type's colour, lightened for text on the dark panels (Dark, Ghost and Dragon are too dark as they are). */
    static int typeText(String type) {
        Integer c = DexScreen.TYPE_COLOR.get(cap(type));
        if (c == null) return 0xFFE6E6E6;
        int r = (c >> 16) & 255, g = (c >> 8) & 255, b = c & 255;
        r += (255 - r) * 2 / 5; g += (255 - g) * 2 / 5; b += (255 - b) * 2 / 5;
        return 0xFF000000 | (r << 16) | (g << 8) | b;
    }

    static String kind(String k) { return "p".equals(k) ? "Physical" : "s".equals(k) ? "Special" : "o".equals(k) ? "Status" : k == null ? "" : k; }

    static String cap(String s) { return s == null || s.isEmpty() ? "" : s.substring(0, 1).toUpperCase(Locale.US) + s.substring(1); }

    static String trim(double d) { return d == Math.rint(d) ? String.valueOf((int) d) : String.valueOf(d); }
}
