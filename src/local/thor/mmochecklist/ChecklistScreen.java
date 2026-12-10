package local.thor.mmochecklist;

import android.content.ContentValues;
import android.database.Cursor;
import android.database.sqlite.SQLiteDatabase;
import android.graphics.drawable.GradientDrawable;
import android.view.Gravity;
import android.view.View;
import android.view.ViewGroup;
import android.widget.BaseAdapter;
import android.widget.Button;
import android.widget.CheckBox;
import android.widget.LinearLayout;
import android.widget.ListView;
import android.widget.TextView;

import java.util.ArrayList;
import java.util.HashSet;
import java.util.List;
import java.util.Set;

/** The story checklist for the picked character and region: steps under place headings, tap a step to tick it. */
final class ChecklistScreen {
    final Base a;
    final LinearLayout root, bar;
    final ListView list;
    final List<MainActivity.Row> rows = new ArrayList<>();
    final Set<Integer> done = new HashSet<>();
    final boolean paneOnly;   // on the top screen beside the Here list
    MainActivity.Row hereRow; // the heading that gets the "you are here" chip
    final BaseAdapter adapter;
    final TextView count;
    final long user;
    final String region;
    int total;

    /** onOptions opens the character and region picker; pass null to leave the Options button out. */
    ChecklistScreen(Base a, Runnable onOptions) {
        paneOnly = onOptions == null;
        this.a = a;
        user = Base.prefs.getLong("user", -1);
        region = Base.prefs.getString("region", MainActivity.REGIONS[0]);

        String sql = "SELECT p." + region + "ProgressId, p.TaskLabel, p." + region + "Id,"
                + " (SELECT Title FROM " + region + "Class c WHERE c." + region + "Id = p." + region + "Id LIMIT 1)"
                + " FROM " + region + "ProgressClass p ORDER BY p." + region + "ProgressId";
        int lastLoc = Integer.MIN_VALUE;
        try (Cursor c = Base.guide.rawQuery(sql, null)) {
            while (c.moveToNext()) {
                if (c.getInt(2) != lastLoc) {
                    lastLoc = c.getInt(2);
                    MainActivity.Row heading = new MainActivity.Row(true, -1, c.isNull(3) ? "?" : c.getString(3));
                    heading.place = a.dex().placeNamed(region, heading.text);
                    rows.add(heading);
                }
                rows.add(new MainActivity.Row(false, c.getInt(0), MainActivity.tidy(c.getString(1))));
                total++;
            }
        }

        root = a.vbox();
        bar = a.hbox();
        bar.setGravity(Gravity.CENTER_VERTICAL);
        bar.setPadding(a.dp(16), a.dp(6), a.dp(8), a.dp(6));
        bar.setBackgroundColor(MainActivity.BAR);
        String name;
        try (Cursor c = Base.save.rawQuery("SELECT name FROM users WHERE id=?", new String[]{String.valueOf(user)})) {
            name = c.moveToFirst() ? c.getString(0) : "?";
        }
        TextView title = a.label(name + " · " + region, 20, true, 0);
        bar.addView(title, new LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1));
        count = a.label("", 16, false, 0);
        count.setPadding(0, 0, a.dp(8), 0);
        bar.addView(count);
        Button next = a.button("Next step");
        bar.addView(next);
        if (onOptions != null) {
            Button options = a.button("Character"); // the Character and region screen; the rail has Options
            options.setOnClickListener(v -> onOptions.run());
            bar.addView(options);
        }
        a.addPaneButtons(bar, this);
        root.addView(bar);

        list = new ListView(a);
        list.setDivider(null);
        root.addView(list, new LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, 0, 1));

        adapter = new BaseAdapter() {
            public int getCount() { return rows.size(); }
            public Object getItem(int i) { return rows.get(i); }
            public long getItemId(int i) { return i; }
            public int getViewTypeCount() { return 2; }
            public int getItemViewType(int i) { return rows.get(i).header ? 0 : 1; }
            public boolean isEnabled(int i) { return !rows.get(i).header || rows.get(i).place != null; } // a heading is tappable when the map has its place

            public View getView(int i, View reuse, ViewGroup parent) {
                MainActivity.Row r = rows.get(i);
                if (r.header) {
                    LinearLayout h = (LinearLayout) reuse;
                    if (h == null) {
                        h = a.hbox();
                        h.setGravity(Gravity.CENTER_VERTICAL);
                        h.setPadding(a.dp(16), a.dp(14), a.dp(16), a.dp(4));
                        TextView heading = a.label("", 15, true, 0);
                        heading.setTextColor(MainActivity.ACCENT);
                        h.addView(heading);
                        TextView link = a.label("Map ›", 13, false, 0); // shown when tapping the heading opens the map there
                        link.setTextColor(MainActivity.ACCENT);
                        GradientDrawable outline = a.rounded(0x00000000, 17);
                        outline.setStroke(a.dp(1), MainActivity.ACCENT);
                        link.setBackground(outline);
                        link.setPadding(a.dp(8), a.dp(2), a.dp(8), a.dp(2));
                        LinearLayout.LayoutParams at = new LinearLayout.LayoutParams(ViewGroup.LayoutParams.WRAP_CONTENT, ViewGroup.LayoutParams.WRAP_CONTENT);
                        at.leftMargin = a.dp(8);
                        h.addView(link, at);
                        TextView hereChip = a.label("you are here", 13, true, 0); // beside the heading the Here pane follows
                        hereChip.setTextColor(MainActivity.BAR);
                        hereChip.setBackground(a.rounded(MainActivity.TEAL, 17));
                        hereChip.setPadding(a.dp(8), a.dp(2), a.dp(8), a.dp(2));
                        LinearLayout.LayoutParams at2 = new LinearLayout.LayoutParams(ViewGroup.LayoutParams.WRAP_CONTENT, ViewGroup.LayoutParams.WRAP_CONTENT);
                        at2.leftMargin = a.dp(8);
                        h.addView(hereChip, at2);
                    }
                    ((TextView) h.getChildAt(0)).setText(r.text);
                    h.getChildAt(1).setVisibility(r.place != null ? View.VISIBLE : View.GONE);
                    h.getChildAt(2).setVisibility(r == hereRow ? View.VISIBLE : View.GONE);
                    return h;
                }
                LinearLayout box;
                if (reuse != null) box = (LinearLayout) reuse;
                else {
                    box = a.hbox();
                    box.setPadding(a.dp(8), a.dp(8), a.dp(16), a.dp(8));
                    CheckBox cb = new CheckBox(a);
                    cb.setClickable(false); // the whole row toggles
                    cb.setFocusable(false);
                    box.addView(cb);
                    box.addView(a.label("", 18, false, 0), new LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1));
                }
                boolean isDone = done.contains(r.stepId);
                ((CheckBox) box.getChildAt(0)).setChecked(isDone);
                TextView t = (TextView) box.getChildAt(1);
                t.setText(r.text);
                t.setAlpha(isDone ? 0.45f : 1f);
                return box;
            }
        };
        list.setAdapter(adapter);

        list.setOnItemClickListener((parent, view, pos, id) -> {
            MainActivity.Row r = rows.get(pos);
            if (r.header) { a.openOnMap(r.place); return; }
            String[] key = {String.valueOf(user), region, String.valueOf(r.stepId)};
            if (done.remove(r.stepId)) {
                Base.save.delete("done", "user=? AND region=? AND step=?", key);
            } else {
                ContentValues cv = new ContentValues();
                cv.put("user", user);
                cv.put("region", region);
                cv.put("step", r.stepId);
                Base.save.insertWithOnConflict("done", null, cv, SQLiteDatabase.CONFLICT_IGNORE);
                done.add(r.stepId);
            }
            markHere();
            adapter.notifyDataSetChanged();
            count.setText(done.size() + " / " + total);
            a.checklistChanged(); // the other window's checklist, and the Here pane, follow
        });
        next.setOnClickListener(v -> list.setSelection(MainActivity.firstOpen(rows, done)));

        reload();
        list.post(() -> list.setSelection(MainActivity.firstOpen(rows, done))); // once it has a size, or the jump is lost
    }

    /** Reads the ticks again, for when the other window changed them. */
    void reload() {
        done.clear();
        try (Cursor c = Base.save.rawQuery("SELECT step FROM done WHERE user=? AND region=?", new String[]{String.valueOf(user), region})) {
            while (c.moveToNext()) done.add(c.getInt(0));
        }
        markHere();
        adapter.notifyDataSetChanged();
        count.setText(done.size() + " / " + total);
    }

    /** Only as a pane beside the Here list (no Options button): the Checklist tab has Next step for this. */
    void markHere() { hereRow = paneOnly ? here() : null; }

    /** The heading above the first unticked step: where the guide has you now. Null when everything is ticked. */
    MainActivity.Row here() {
        for (int i = 0; i < rows.size(); i++) {
            MainActivity.Row r = rows.get(i);
            if (r.header || done.contains(r.stepId)) continue;
            for (int k = i; k >= 0; k--) if (rows.get(k).header) return rows.get(k);
            return null;
        }
        return null;
    }
}
