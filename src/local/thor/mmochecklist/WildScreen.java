package local.thor.mmochecklist;

import android.text.Editable;
import android.text.InputType;
import android.text.TextWatcher;
import android.view.Gravity;
import android.view.View;
import android.view.ViewGroup;
import android.view.inputmethod.EditorInfo;
import android.widget.BaseAdapter;
import android.widget.Button;
import android.widget.EditText;
import android.widget.ImageView;
import android.widget.LinearLayout;
import android.widget.ListView;
import android.widget.PopupMenu;
import android.widget.TextView;

import java.util.ArrayList;
import java.util.List;
import java.util.Objects;

/**
 * A guide's Wild Encounters, laid out the way the guide lays them out: area by area in the game's order, each with its
 * kind (Land route, City / Town...), then one group per spot and method (with the rod and the HM it needs) listing
 * each Pokémon's level, chance in the morning, by day and at night, and EV yield. Static encounters show their note
 * instead of a chance. The shared filters and search apply.
 */
public final class WildScreen {
    static final int MATCH = ViewGroup.LayoutParams.MATCH_PARENT, WRAP = ViewGroup.LayoutParams.WRAP_CONTENT;
    static final int AREA = 0, GROUP = 1, ROW = 2;
    static final int LV_DP = 52, CHANCE_DP = 58; // narrow enough that names fit in half the top screen (Area layout)

    interface Target { void open(Dex.Mon m, String locKey); }

    final Base a;
    final Dex dex;
    final LinearLayout root;
    final ListView list;
    final EditText search;
    final TextView count;
    final List<Object[]> lines = new ArrayList<>(); // {AREA, area, kind} | {GROUP, spot, method label, needs} | {ROW, Row}
    final List<Integer> areas = new ArrayList<>(); // the lines of the area headings, for Jump to area
    final String[] times = GuideEntry.columns(); // Morning/Day/Night, Day/Night, or one Chance column, as the guide has
    Target target; // on the top screen: open the tapped Pokémon in the other pane

    WildScreen(Base a, Dex dex) {
        this.a = a;
        this.dex = dex;
        root = a.vbox();
        LinearLayout bar = a.hbox();
        bar.setGravity(Gravity.CENTER_VERTICAL);
        bar.setPadding(a.dp(16), a.dp(6), a.dp(8), a.dp(6));
        bar.setBackgroundColor(MainActivity.BAR);
        search = new EditText(a);
        search.setHint(dex.hasInfo() ? "Search by name, type or ability" : "Search by name"); // PokeMMO's matches names only
        search.setSingleLine();
        search.setInputType(InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_FLAG_NO_SUGGESTIONS);
        // landscape keyboards otherwise go full-screen and hide the app
        search.setImeOptions(EditorInfo.IME_FLAG_NO_EXTRACT_UI | EditorInfo.IME_ACTION_DONE);
        search.addTextChangedListener(new TextWatcher() {
            public void beforeTextChanged(CharSequence s, int i, int j, int k) { }
            public void onTextChanged(CharSequence s, int i, int j, int k) { }
            public void afterTextChanged(Editable s) {
                if (s.toString().equals(a.filters.name)) return;
                a.filters.name = s.toString(); // the shared search, as in the Pokédex
                a.filtersChanged();
                refresh();
            }
        });
        bar.addView(search, new LinearLayout.LayoutParams(0, WRAP, 1));
        count = a.label("", 13, false, 0);
        count.setAlpha(0.6f);
        count.setPadding(a.dp(8), 0, a.dp(8), 0);
        bar.addView(count);
        Button jump = a.button("Jump to area ▾");
        jump.setOnClickListener(v -> {
            PopupMenu menu = new PopupMenu(a, jump);
            for (int i = 0; i < areas.size(); i++) {
                Object[] h = lines.get(areas.get(i));
                menu.getMenu().add(0, i, i, h[1] + (Base.game.builtIn() ? " · " + h[2] : "")); // PokeMMO has a Route 1 in two regions
            }
            menu.setOnMenuItemClickListener(item -> { showLine(areas.get(item.getItemId())); return true; });
            menu.show();
        });
        bar.addView(jump);
        a.addPaneButtons(bar, this);
        root.addView(bar);
        if (!Base.game.dayparts.isEmpty()) { // the guide's note on the hours of each time of day
            TextView note = GuideEntry.dimmed(a.label("Day parts: " + Base.game.dayparts, 13, false, 0));
            note.setPadding(a.dp(16), a.dp(6), a.dp(16), a.dp(2));
            root.addView(note);
        }

        list = new ListView(a);
        list.setDivider(null);
        list.setPadding(a.dp(6), 0, a.dp(6), a.dp(12));
        list.setClipToPadding(false);
        list.setAdapter(new Adapter());
        list.setOnItemClickListener((p, v, pos, id) -> {
            Object[] line = lines.get(pos);
            if ((int) line[0] != ROW) return;
            Dex.Row r = (Dex.Row) line[1];
            Dex.Mon m = dex.mon(r.mon);
            if (target != null) target.open(m, r.locKey); else a.openEntry(m, r.locKey);
        });
        root.addView(list, new LinearLayout.LayoutParams(MATCH, 0, 1));
        refresh();
    }

    /** Called whenever the filters may have changed, and when the tab is shown. */
    void refresh() {
        if (!search.getText().toString().equals(a.filters.name)) search.setText(a.filters.name);
        lines.clear();
        areas.clear();
        String area = null, group = null;
        int shownAreas = 0;
        List<Dex.Row> rows = dex.rowsMatching(a.filters);
        if (Base.game.builtIn()) rows = byPlace(rows);
        for (Dex.Row r : rows) {
            if (!(r.region + "|" + r.area).equals(area)) {
                area = r.region + "|" + r.area;
                group = null;
                areas.add(lines.size());
                lines.add(new Object[]{AREA, r.area, r.kind != null ? r.kind : r.region, new java.util.HashSet<Integer>()}); // PokeMMO's: its region
                shownAreas++;
            }
            // the sub-area: "B3F", "Gym" (PokeMMO writes "Mt. Moon (B1F)")
            String spot = r.place.equals(r.area) ? "" : r.place.substring(r.area.length()).trim().replaceAll("^\\((.*)\\)$", "$1");
            boolean season = r.season != null && !r.season.equals("Any") && !a.filters.season.active(); // PokeMMO's
            String method = r.methodLabel() + (season ? " · " + r.season : "");
            String g = spot + "|" + method + "|" + r.needs;
            if (!g.equals(group)) {
                group = g;
                lines.add(new Object[]{GROUP, spot, method, r.needs});
            }
            lines.add(new Object[]{ROW, r});
            ((java.util.Set<Integer>) lines.get(areas.get(areas.size() - 1))[3]).add(r.mon); // the area's Pokémon, for its caught count
        }
        count.setText(shownAreas + (shownAreas == 1 ? " area" : " areas"));
        ((BaseAdapter) list.getAdapter()).notifyDataSetChanged();
    }

    /** PokeMMO's rows go Pokémon by Pokémon: gathered place by place, region by region (in game order) and A to Z
     *  in each (Route 2 before Route 10), and each place's by part, method and season. */
    static List<Dex.Row> byPlace(List<Dex.Row> rows) {
        java.util.Map<String, List<Dex.Row>> by = new java.util.LinkedHashMap<>();
        List<String> regions = new ArrayList<>();
        for (Dex.Row r : rows) {
            if (!regions.contains(r.region)) regions.add(r.region); // the rows come region by region
            by.computeIfAbsent(r.region + "|" + r.area, k -> new ArrayList<>()).add(r);
        }
        List<List<Dex.Row>> places = new ArrayList<>(by.values());
        places.sort(java.util.Comparator.comparingInt((List<Dex.Row> g) -> regions.indexOf(g.get(0).region))
                .thenComparing(g -> natural(g.get(0).area)));
        List<String> seasons = java.util.Arrays.asList(Filters.SEASONS);
        List<Dex.Row> out = new ArrayList<>();
        for (List<Dex.Row> g : places) {
            g.sort(java.util.Comparator.comparing((Dex.Row r) -> r.place).thenComparing(Dex.Row::methodLabel)
                    .thenComparingInt(r -> seasons.indexOf(r.season)));
            out.addAll(g);
        }
        return out;
    }

    /** A name that sorts numbers by value: "route 0002" before "route 0010". */
    public static String natural(String name) {
        StringBuilder b = new StringBuilder(), digits = new StringBuilder();
        for (char c : (name.toLowerCase(java.util.Locale.US) + " ").toCharArray()) {
            if (Character.isDigit(c)) { digits.append(c); continue; }
            if (digits.length() > 0) { for (int i = digits.length(); i < 6; i++) b.append('0'); b.append(digits); digits.setLength(0); }
            b.append(c);
        }
        return b.toString();
    }

        void showLine(int i) { list.setSelection(i); }

    /** For Back: how far down the list was. */
    Object[] save() { return new Object[]{list.getFirstVisiblePosition()}; }

    void restore(Object[] s) { showLine((int) s[0]); }

    /** Scrolls to an area's heading (from the area list, or a row of a Pokémon's entry). */
    void jumpTo(String area) {
        for (int i = 0; i < lines.size(); i++)
            if ((int) lines.get(i)[0] == AREA && Objects.equals(lines.get(i)[1], area)) { list.setSelection(i); return; }
        a.toast(area + " has nothing matching your filters");
    }

    final class Adapter extends BaseAdapter {
        public int getCount() { return lines.size(); }
        public Object getItem(int i) { return lines.get(i); }
        public long getItemId(int i) { return i; }
        @Override public int getViewTypeCount() { return 3; }
        @Override public int getItemViewType(int i) { return (int) lines.get(i)[0]; }
        @Override public boolean isEnabled(int i) { return (int) lines.get(i)[0] == ROW; }

        public View getView(int i, View reuse, ViewGroup parent) {
            Object[] line = lines.get(i);
            int type = (int) line[0];
            if (type == AREA) {
                LinearLayout box = reuse != null ? (LinearLayout) reuse : areaView();
                ((TextView) box.getChildAt(0)).setText((String) line[1]);
                @SuppressWarnings("unchecked") java.util.Set<Integer> mons = (java.util.Set<Integer>) line[3];
                int got = 0;
                for (int mon : mons) if (Base.caught(mon)) got++;
                ((TextView) box.getChildAt(1)).setText((line[2] == null ? "" : line[2] + " · ") + got + " of " + mons.size() + " caught");
                return box;
            }
            if (type == GROUP) {
                LinearLayout box = reuse != null ? (LinearLayout) reuse : groupView();
                String spot = (String) line[1], method = (String) line[2], needs = (String) line[3];
                LinearLayout text = (LinearLayout) box.getChildAt(0);
                ((TextView) text.getChildAt(0)).setText(spot.isEmpty() ? method : spot + " · " + method);
                ((TextView) text.getChildAt(1)).setText(needs == null ? "" : "needs " + needs);
                text.getChildAt(1).setVisibility(needs == null ? View.GONE : View.VISIBLE);
                boolean chances = !method.startsWith("Static"); // statics have a note, not a chance
                for (int k = 0; k < times.length; k++) box.getChildAt(2 + k).setVisibility(chances ? View.VISIBLE : View.INVISIBLE);
                return box;
            }
            Dex.Row r = (Dex.Row) line[1];
            Dex.Mon m = dex.mon(r.mon);
            LinearLayout box = reuse != null ? (LinearLayout) reuse : rowView();
            ((ImageView) box.getChildAt(0)).setImageBitmap(dex.sprite(m));
            a.markCaught((ImageView) box.getChildAt(0), m, true);
            LinearLayout text = (LinearLayout) box.getChildAt(1);
            ((TextView) text.getChildAt(0)).setText(m.name);
            String ev = GuideEntry.evText(m.ev);
            ((TextView) text.getChildAt(1)).setText((r.note != null ? r.note : ev.isEmpty() ? "" : "EVs: " + ev));
            ((TextView) box.getChildAt(2)).setText(Dex.levels(r.min, r.max)); // under the "Lv." heading
            boolean chances = r.note == null;
            for (int k = 0; k < times.length; k++) {
                String at = r.at(times[k]);
                TextView t = (TextView) box.getChildAt(3 + k);
                t.setText(chances ? at : "");
                t.setAlpha("--".equals(at) ? 0.35f : 1f);
            }
            return box;
        }
    }

    LinearLayout areaView() {
        LinearLayout box = a.hbox();
        box.setGravity(Gravity.BOTTOM);
        box.setPadding(a.dp(8), a.dp(16), a.dp(8), a.dp(4));
        TextView name = a.label("", 20, true, 0);
        name.setTextColor(MainActivity.ACCENT);
        box.addView(name);
        TextView kind = a.label("", 13, false, 0);
        kind.setAlpha(0.6f);
        kind.setPadding(a.dp(10), 0, 0, a.dp(2));
        box.addView(kind);
        return box;
    }

    LinearLayout groupView() {
        LinearLayout box = a.hbox();
        box.setGravity(Gravity.CENTER_VERTICAL);
        box.setPadding(a.dp(8), a.dp(8), a.dp(6), a.dp(4)); // right edge as the rows', so the columns line up
        LinearLayout text = a.vbox(); // the HM needed goes under the name, so the columns fit in half a screen
        TextView what = a.label("", 15, true, 0);
        what.setTextColor(DexScreen.WHITE);
        text.addView(what);
        TextView needs = a.label("", 13, false, 0);
        needs.setAlpha(0.6f);
        text.addView(needs);
        box.addView(text, new LinearLayout.LayoutParams(0, WRAP, 1));
        TextView lv = a.label("Lv.", 13, true, 0);
        lv.setAlpha(0.7f);
        box.addView(lv, new LinearLayout.LayoutParams(a.dp(LV_DP), WRAP));
        for (String s : times) {
            TextView t = a.label(s, 13, true, 0);
            t.setAlpha(0.7f);
            box.addView(t, new LinearLayout.LayoutParams(a.dp(CHANCE_DP), WRAP));
        }
        return box;
    }

    LinearLayout rowView() {
        LinearLayout box = a.hbox();
        box.setGravity(Gravity.CENTER_VERTICAL);
        box.setPadding(a.dp(6), a.dp(4), a.dp(6), a.dp(4));
        box.setLayoutParams(new ListView.LayoutParams(MATCH, WRAP));
        box.setBackground(a.rounded(DexScreen.TILE, 4)); // the same tile as in the Pokédex list
        box.addView(new ImageView(a), new LinearLayout.LayoutParams(a.dp(44), a.dp(44)));
        LinearLayout text = a.vbox();
        text.setPadding(a.dp(8), 0, 0, 0);
        TextView name = a.label("", 17, true, 0);
        name.setSingleLine();
        name.setEllipsize(android.text.TextUtils.TruncateAt.END); // a long form name in a narrow pane, rather than two lines
        name.setTextColor(DexScreen.WHITE);
        text.addView(name);
        TextView sub = a.label("", 13, false, 0);
        sub.setAlpha(0.6f);
        text.addView(sub);
        box.addView(text, new LinearLayout.LayoutParams(0, WRAP, 1));
        box.addView(a.label("", 15, false, 0), new LinearLayout.LayoutParams(a.dp(LV_DP), WRAP));
        for (int k = 0; k < times.length; k++) box.addView(a.label("", 15, false, 0), new LinearLayout.LayoutParams(a.dp(CHANCE_DP), WRAP));
        return box;
    }
}
