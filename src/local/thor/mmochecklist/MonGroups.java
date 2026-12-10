package local.thor.mmochecklist;

import android.view.Gravity;
import android.view.View;
import android.view.ViewGroup;
import android.widget.BaseAdapter;
import android.widget.ImageView;
import android.widget.LinearLayout;
import android.widget.TextView;

import java.util.ArrayList;
import java.util.Collections;
import java.util.HashSet;
import java.util.LinkedHashMap;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Map;
import java.util.Set;

/**
 * The Pokémon at a place, one tile each: the Map's panel, the top screen's "Here" pane and the Atlas. A Pokémon found
 * several ways (methods, seasons, hordes) starts collapsed to its best chances, and its toggle lists each way under it.
 */
public final class MonGroups extends BaseAdapter {
    final Base a;
    final Dex dex;
    final String[] times;
    final boolean compact; // a narrow pane: the chances on one line under the name, not in columns
    final List<Object> lines = new ArrayList<>(); // a Pokémon's rows (a List), or one row of an opened Pokémon
    final Set<Integer> open = new HashSet<>();     // the Pokémon whose ways are listed
    List<Dex.Row> rows = new ArrayList<>();

    MonGroups(Base a, Dex dex, String[] times, boolean compact) {
        this.a = a;
        this.dex = dex;
        this.times = times;
        this.compact = compact;
    }

    void set(List<Dex.Row> rows) {
        this.rows = rows;
        regroup();
    }

    void regroup() {
        Map<Integer, List<Dex.Row>> by = new LinkedHashMap<>();
        for (Dex.Row r : rows) by.computeIfAbsent(r.mon, k -> new ArrayList<>()).add(r);
        lines.clear();
        for (List<Dex.Row> g : by.values()) {
            lines.add(g);
            if (g.size() > 1 && open.contains(g.get(0).mon)) lines.addAll(g);
        }
        notifyDataSetChanged();
    }

    /** The Pokémon on line i. */
    @SuppressWarnings("unchecked")
    Dex.Mon mon(int i) {
        Object l = lines.get(i);
        return dex.mon(l instanceof Dex.Row ? ((Dex.Row) l).mon : ((List<Dex.Row>) l).get(0).mon);
    }

    /** A Pokémon's best chance at one time of day, over its ways: the highest percentage, else the first other word
     *  ("Lure"), else the first ("--"). */
    public static String best(List<String> chances) {
        String top = null, word = null;
        double most = -1;
        for (String s : chances) {
            if (s == null) continue;
            try {
                double v = Double.parseDouble(s.replace("%", "").trim());
                if (v > most) { most = v; top = s; }
            } catch (NumberFormatException e) {
                if (word == null && !s.startsWith("-")) word = s;
            }
        }
        return top != null ? top : word != null ? word : chances.isEmpty() ? null : chances.get(0);
    }

    /** One way as the lists always said it; several as "Grass, Sweet Scent · Lv 2-5", over all of them. */
    static String ways(List<Dex.Row> g, Filters f) {
        if (g.size() == 1) return DexScreen.how(g.get(0), f);
        Set<String> how = new LinkedHashSet<>();
        int min = Integer.MAX_VALUE, max = 0;
        for (Dex.Row r : g) {
            how.add(r.methodLabel());
            min = Math.min(min, r.min);
            max = Math.max(max, r.max);
        }
        return String.join(", ", how) + " · Lv. " + Dex.levels(min, max);
    }

    public int getCount() { return lines.size(); }
    public Object getItem(int i) { return lines.get(i); }
    public long getItemId(int i) { return i; }
    @Override public int getViewTypeCount() { return 2; }
    @Override public int getItemViewType(int i) { return lines.get(i) instanceof Dex.Row ? 1 : 0; }

    @SuppressWarnings("unchecked")
    public View getView(int i, View reuse, ViewGroup parent) {
        Object l = lines.get(i);
        boolean way = l instanceof Dex.Row;
        List<Dex.Row> g = way ? Collections.singletonList((Dex.Row) l) : (List<Dex.Row>) l;
        LinearLayout box = reuse != null ? (LinearLayout) reuse : tile(way);
        Object[] t = (Object[]) box.getTag();
        Dex.Mon m = dex.mon(g.get(0).mon);
        ((ImageView) t[0]).setImageBitmap(dex.sprite(m));
        a.markCaught((ImageView) t[0], m, true);
        ((TextView) t[1]).setText(m.name);
        ((TextView) t[2]).setText(ways(g, a.filters));
        String[] at = new String[times.length];
        for (int k = 0; k < times.length; k++) {
            List<String> each = new ArrayList<>();
            for (Dex.Row r : g) each.add(r.at(times[k]));
            at[k] = best(each);
        }
        if (compact) ((TextView) t[3]).setText(String.join("\u00A0· ", at)); // a no-break space: a line may end with the dot, never start with it
        else for (int k = 0; k < times.length; k++) ((TextView) box.getChildAt(3 + k)).setText(at[k]);
        TextView toggle = (TextView) t[4];
        int id = g.get(0).mon;
        boolean several = !way && g.size() > 1, opened = several && open.contains(id);
        toggle.setVisibility(several ? View.VISIBLE : compact ? View.GONE : View.INVISIBLE); // invisible: the columns stay lined up; a narrow tile has none and needs the room
        toggle.setText((opened ? "▾ " : "▸ ") + g.size());
        toggle.setContentDescription((opened ? "Hide " : "Show ") + g.size() + " ways to find " + m.name);
        toggle.setOnClickListener(v -> { if (!open.remove(id)) open.add(id); regroup(); });
        return box;
    }

    /** A Pokémon's tile, or (way) one of its ways under it: indented, without the picture and name. */
    LinearLayout tile(boolean way) {
        LinearLayout box = a.hbox();
        box.setGravity(Gravity.CENTER_VERTICAL);
        box.setPadding(a.dp(way ? (compact ? 50 : 62) : 6), a.dp(way ? 4 : 6), a.dp(6), a.dp(way ? 4 : 6));
        box.setBackground(a.rounded(way ? MainActivity.PANE : DexScreen.TILE, 4));
        ImageView img = new ImageView(a);
        int size = a.dp(compact ? 36 : 48);
        box.addView(img, new LinearLayout.LayoutParams(size, size));
        LinearLayout text = a.vbox();
        text.setPadding(a.dp(8), 0, 0, 0);
        TextView name = a.label("", compact ? 15 : 18, true, 0);
        name.setTextColor(DexScreen.WHITE);
        TextView how = a.label("", 13, false, 0);
        how.setAlpha(way ? 0.85f : 0.6f);
        TextView chance = a.label("", 13, false, 0);
        chance.setTextColor(MainActivity.TEAL);
        text.addView(name);
        text.addView(how);
        if (compact) text.addView(chance);
        box.addView(text, new LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1));
        TextView toggle = a.chip("", Filters.OFF);
        LinearLayout.LayoutParams at = new LinearLayout.LayoutParams(ViewGroup.LayoutParams.WRAP_CONTENT, ViewGroup.LayoutParams.WRAP_CONTENT);
        at.leftMargin = a.dp(6);
        at.rightMargin = a.dp(compact ? 0 : 6);
        box.addView(toggle, at); // before the columns, so they line up under the pane's headings
        if (!compact) for (String ignored : times) box.addView(a.label("", 15, false, 0), new LinearLayout.LayoutParams(a.dp(DexScreen.CHANCE_DP), ViewGroup.LayoutParams.WRAP_CONTENT));
        if (way) { img.setVisibility(View.GONE); name.setVisibility(View.GONE); }
        box.setTag(new Object[]{img, name, how, chance, toggle});
        return box;
    }
}
