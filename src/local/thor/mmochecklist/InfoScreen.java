package local.thor.mmochecklist;

import android.text.Editable;
import android.text.InputType;
import android.text.TextWatcher;
import android.view.Gravity;
import android.view.View;
import android.view.ViewGroup;
import android.view.inputmethod.EditorInfo;
import android.widget.Button;
import android.widget.EditText;
import android.widget.ImageView;
import android.widget.LinearLayout;
import android.widget.PopupMenu;
import android.widget.ScrollView;
import android.widget.TextView;

import org.json.JSONArray;
import org.json.JSONObject;

import java.util.ArrayList;
import java.util.List;
import java.util.Locale;

/**
 * A guide's Info section, as its page lays it out: Move Tutors (by place), Move Changes, Ability Changes, Item Changes
 * and Other Changes, with a search over all of it and a jump to each section. Moves open what they do, places open
 * Wild Encounters, items open their entry.
 */
final class InfoScreen {
    static final int MATCH = ViewGroup.LayoutParams.MATCH_PARENT, WRAP = ViewGroup.LayoutParams.WRAP_CONTENT;
    static final int CARD_DP = 200; // a tutor card's width

    final Base a;
    final Dex dex;
    final JSONObject info;
    final LinearLayout root, body;
    final ScrollView scroll;
    final EditText search;
    final TextView count;
    final List<View> heads = new ArrayList<>(); // each section's heading row, for Jump to section
    final List<String> headNames = new ArrayList<>();

    InfoScreen(Base a, Dex dex) {
        this.a = a;
        this.dex = dex;
        JSONObject in = dex.guideInfo();
        info = in != null ? in : new JSONObject();
        root = a.vbox();
        LinearLayout bar = a.hbox();
        bar.setGravity(Gravity.CENTER_VERTICAL);
        bar.setPadding(a.dp(16), a.dp(6), a.dp(8), a.dp(6));
        bar.setBackgroundColor(MainActivity.BAR);
        search = new EditText(a);
        search.setHint("Search tutors, moves, abilities, items");
        search.setSingleLine();
        search.setInputType(InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_FLAG_NO_SUGGESTIONS);
        // landscape keyboards otherwise go full-screen and hide the app
        search.setImeOptions(EditorInfo.IME_FLAG_NO_EXTRACT_UI | EditorInfo.IME_ACTION_DONE);
        search.addTextChangedListener(new TextWatcher() {
            public void beforeTextChanged(CharSequence s, int i, int j, int k) { }
            public void onTextChanged(CharSequence s, int i, int j, int k) { }
            public void afterTextChanged(Editable s) { refresh(); }
        });
        bar.addView(search, new LinearLayout.LayoutParams(0, WRAP, 1));
        count = GuideEntry.dimmed(a.label("", 13, false, 0));
        count.setPadding(a.dp(8), 0, a.dp(8), 0);
        bar.addView(count);
        Button jump = a.button("Jump to section ▾");
        jump.setOnClickListener(v -> {
            PopupMenu menu = new PopupMenu(a, jump);
            for (int i = 0; i < headNames.size(); i++) menu.getMenu().add(0, i, i, headNames.get(i));
            menu.setOnMenuItemClickListener(item -> { scrollTo(heads.get(item.getItemId())); return true; });
            menu.show();
        });
        bar.addView(jump);
        root.addView(bar);
        scroll = new ScrollView(a);
        body = a.vbox();
        body.setPadding(a.dp(16), a.dp(4), a.dp(16), a.dp(16));
        scroll.addView(body);
        root.addView(scroll, new LinearLayout.LayoutParams(MATCH, 0, 1));
        refresh();
    }

    void scrollTo(View v) { scroll.post(() -> scroll.smoothScrollTo(0, v.getTop())); }

    /** Rebuilds the sections, keeping only the entries every search word is found in. */
    void refresh() {
        String[] words = search.getText().toString().toLowerCase(Locale.US).trim().split("\\s+");
        body.removeAllViews();
        heads.clear();
        headNames.clear();
        int matches = 0;

        // ---- move tutors: a card per place ----
        JSONArray tut = info.optJSONArray("TUT");
        if (tut != null) {
            List<View> cards = new ArrayList<>();
            int moves = 0;
            for (int i = 0; i < tut.length(); i++) {
                JSONArray t = tut.optJSONArray(i);
                String place = t.optString(0), area = t.isNull(1) ? null : t.optString(1);
                JSONArray ms = t.optJSONArray(2);
                StringBuilder text = new StringBuilder(place);
                for (int k = 0; ms != null && k < ms.length(); k++) { Dex.Move mv = dex.move(ms.optString(k)); if (mv != null) text.append(' ').append(mv.name); }
                moves += ms == null ? 0 : ms.length();
                if (!matches(text.toString(), words)) continue;
                cards.add(tutorCard(place, area, ms));
            }
            matches += cards.size();
            if (!cards.isEmpty() || words[0].isEmpty()) {
                section("Move Tutors", moves + " moves · " + tut.length() + " places");
                FiltersScreen.Flow flow = new FiltersScreen.Flow(a, a.dp(8));
                for (View c : cards) flow.addView(c);
                body.addView(flow);
                JSONArray rl = info.optJSONArray("RL");
                if (rl != null && rl.length() > 0) {
                    List<String> parts = new ArrayList<>();
                    for (int i = 0; i < rl.length(); i++) parts.add(rl.optJSONArray(i).optString(0) + ": " + rl.optJSONArray(i).optString(1));
                    if (matches(String.join(" ", parts), words)) body.addView(GuideEntry.dimmed(a.label(String.join(" · ", parts), 14, false, 8)));
                }
            }
        }

        // ---- move changes: the guide's columns, old → new where a value changed ----
        JSONArray mc = info.optJSONArray("MC");
        if (mc != null) {
            float[] w = {3f, 1.4f, 1.4f, 1.3f, 1.3f, 0.9f, 4f};
            List<View> rows = new ArrayList<>();
            for (int i = 0; i < mc.length(); i++) {
                JSONObject m = mc.optJSONObject(i);
                Dex.Move mv = dex.move(m.optString("id"));
                if (mv == null) continue;
                JSONArray o = m.optJSONArray("o"), n = m.optJSONArray("w");
                String note = m.optString("note");
                String text = mv.name + " " + mv.type + " " + o + " " + n + " " + note;
                if (!matches(text, words)) continue;
                String effect = n.optString(5).isEmpty() ? o.optString(5) : n.optString(5);
                LinearLayout r = row(w, mv.name + (m.optInt("new") == 1 ? "  NEW" : ""), GuideEntry.cap(mv.type),
                        change(o.optString(1), n.optString(1)), change(o.optString(2), n.optString(2)),
                        change(o.optString(3), n.optString(3)), change(o.optString(4), n.optString(4)), effect);
                colorType((TextView) r.getChildAt(1), mv.type);
                r.setOnClickListener(v -> GuideEntry.showMove(a, mv));
                LinearLayout box = a.vbox();
                box.addView(r);
                if (!note.isEmpty()) {
                    TextView t = GuideEntry.dimmed(a.label(note, 13, false, 0));
                    t.setPadding(a.dp(12), 0, a.dp(12), a.dp(6));
                    box.addView(t);
                }
                rows.add(box);
            }
            matches += rows.size();
            if (!rows.isEmpty() || words[0].isEmpty()) {
                section("Move Changes", mc.length() + " moves");
                body.addView(head(w, "Move", "Type", "Cat.", "Power", "Acc.", "PP", "Effect"));
                for (View r : rows) body.addView(r);
            }
        }

        // ---- ability changes ----
        JSONArray ab = info.optJSONArray("AB");
        if (ab != null) {
            float[] w = {2f, 4f, 4f};
            List<View> rows = new ArrayList<>();
            for (int i = 0; i < ab.length(); i++) {
                JSONArray x = ab.optJSONArray(i);
                String before = x.optString(1);
                if (!matches(x.optString(0) + " " + before + " " + x.optString(2), words)) continue;
                LinearLayout r = row(w, x.optString(0) + (before.isEmpty() ? "  NEW" : ""), before.isEmpty() ? "—" : before, x.optString(2));
                r.getChildAt(1).setAlpha(0.6f);
                rows.add(r);
            }
            matches += rows.size();
            if (!rows.isEmpty() || words[0].isEmpty()) {
                section("Ability Changes", ab.length() + " abilities");
                body.addView(head(w, "Ability", "Before", "Now"));
                for (View r : rows) body.addView(r);
            }
        }

        // ---- item changes: with the item's icon, opening the item ----
        JSONArray ic = info.optJSONArray("IC");
        if (ic != null) {
            List<Dex.Item> items = dex.items();
            List<View> rows = new ArrayList<>();
            for (int i = 0; i < ic.length(); i++) {
                JSONArray x = ic.optJSONArray(i);
                if (!matches(x.optString(0) + " " + x.optString(2), words)) continue;
                Dex.Item it = null;
                for (Dex.Item c : items) if (x.optString(1).equals(c.key)) it = c;
                LinearLayout r = a.hbox();
                r.setGravity(Gravity.CENTER_VERTICAL);
                r.setPadding(a.dp(12), a.dp(5), a.dp(12), a.dp(5));
                r.setBackground(new DexScreen.RowRule(a.dp(12), a.dp(1)));
                ImageView icon = new ImageView(a);
                if (it != null) icon.setImageBitmap(dex.itemIcon(it));
                r.addView(icon, new LinearLayout.LayoutParams(a.dp(32), a.dp(32)));
                TextView name = a.label(x.optString(0), 15, true, 0);
                name.setPadding(a.dp(6), 0, a.dp(8), 0);
                r.addView(name, new LinearLayout.LayoutParams(0, WRAP, 2));
                r.addView(a.label(x.optString(2), 15, false, 0), new LinearLayout.LayoutParams(0, WRAP, 5));
                Dex.Item open = it;
                if (open != null) r.setOnClickListener(v -> ItemsScreen.show(a, dex, open));
                rows.add(r);
            }
            matches += rows.size();
            if (!rows.isEmpty() || words[0].isEmpty()) {
                section("Item Changes", ic.length() + " items");
                for (View r : rows) body.addView(r);
            }
        }

        // ---- other changes ----
        JSONArray misc = info.optJSONArray("MISC");
        if (misc != null) {
            List<View> rows = new ArrayList<>();
            for (int i = 0; i < misc.length(); i++) {
                if (!matches(misc.optString(i), words)) continue;
                TextView t = a.label("•  " + misc.optString(i), 15, false, 0);
                t.setPadding(0, a.dp(3), 0, a.dp(3));
                rows.add(t);
            }
            matches += rows.size();
            if (!rows.isEmpty() || words[0].isEmpty()) {
                section("Other Changes", String.valueOf(misc.length()));
                for (View r : rows) body.addView(r);
            }
        }

        count.setText(words[0].isEmpty() ? "" : matches + (matches == 1 ? " match" : " matches"));
        if (!words[0].isEmpty() && matches == 0) body.addView(GuideEntry.dimmed(a.label("Nothing matches your search.", 15, false, 16)));
    }

    // ---------- pieces ----------

    static boolean matches(String text, String[] words) {
        String t = text.toLowerCase(Locale.US);
        for (String w : words) if (!w.isEmpty() && !t.contains(w)) return false;
        return true;
    }

    /** "35 → 70" where the guide changed a value, else the value; the guide leaves unchanged ones blank. */
    static String change(String before, String now) {
        if (before.isEmpty()) return now;
        if (now.isEmpty() || before.equals(now)) return before;
        return before + " → " + now;
    }

    void section(String title, String small) {
        LinearLayout h = a.hbox();
        h.setGravity(Gravity.BOTTOM);
        TextView t = a.label(title.toUpperCase(Locale.US), 17, true, 16);
        t.setTextColor(MainActivity.ACCENT);
        h.addView(t);
        TextView s = GuideEntry.dimmed(a.label(small.toUpperCase(Locale.US), 12, true, 0));
        s.setPadding(a.dp(10), 0, 0, a.dp(6));
        h.addView(s);
        body.addView(h);
        heads.add(h);
        headNames.add(title);
    }

    View tutorCard(String place, String area, JSONArray moves) {
        LinearLayout card = a.vbox();
        card.setBackground(a.rounded(DexScreen.TILE, 6));
        card.setPadding(a.dp(10), a.dp(8), a.dp(10), a.dp(8));
        TextView name = a.label(place, 15, true, 0);
        name.setTextColor(area != null ? MainActivity.ACCENT : DexScreen.WHITE);
        if (area != null) {
            name.setText(place + " ›");
            name.setOnClickListener(v -> a.openArea(area));
        }
        card.addView(name);
        // a place with many moves gets a double-width card with its moves in two columns, as the guide does
        boolean wide = moves != null && moves.length() >= 10;
        ViewGroup list = wide ? new FiltersScreen.Flow(a, 0) : card;
        for (int k = 0; moves != null && k < moves.length(); k++) {
            Dex.Move mv = dex.move(moves.optString(k));
            if (mv == null) continue;
            TextView m = a.label(mv.name, 14, false, 0);
            m.setPadding(0, a.dp(3), 0, a.dp(3));
            if (wide) m.setWidth(a.dp(CARD_DP - 10));
            colorType(m, mv.type);
            m.setOnClickListener(v -> GuideEntry.showMove(a, mv));
            list.addView(m);
        }
        if (wide) card.addView(list);
        card.setMinimumWidth(a.dp(wide ? CARD_DP * 2 + 8 : CARD_DP));
        return card;
    }

    void colorType(TextView t, String type) { t.setTextColor(GuideEntry.typeText(type)); }

    LinearLayout head(float[] w, String... cells) {
        LinearLayout r = a.hbox();
        r.setPadding(a.dp(12), a.dp(6), a.dp(12), a.dp(4));
        for (int i = 0; i < cells.length; i++) {
            TextView t = a.label(cells[i], 13, true, 0);
            t.setAlpha(0.7f);
            r.addView(t, new LinearLayout.LayoutParams(0, WRAP, w[i]));
        }
        return r;
    }

    LinearLayout row(float[] w, String... cells) {
        LinearLayout r = a.hbox();
        r.setPadding(a.dp(12), a.dp(7), a.dp(12), a.dp(7));
        for (int i = 0; i < cells.length; i++) {
            TextView t = a.label(cells[i], 15, i == 0, 0);
            if (i == 0) t.setTextColor(DexScreen.WHITE);
            t.setPadding(0, 0, a.dp(6), 0);
            r.addView(t, new LinearLayout.LayoutParams(0, WRAP, w[i]));
        }
        r.setBackground(new DexScreen.RowRule(a.dp(12), a.dp(1)));
        return r;
    }
}
