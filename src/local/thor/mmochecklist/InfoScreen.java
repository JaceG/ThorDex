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
    static final int SMALL_DP = 360; // a written page's short cards, three across on the big screen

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
        search.setHint(info.has("doc") ? "Search the guide's info" : "Search tutors, moves, abilities, items");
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

        // ---- a guide whose Info is a written page (RiverTeal): its sections and cards, in its order ----
        JSONArray doc = info.optJSONArray("doc");
        for (int i = 0; doc != null && i < doc.length(); i++) matches += docSection(doc.optJSONObject(i), words);

        count.setText(words[0].isEmpty() ? "" : matches + (matches == 1 ? " match" : " matches"));
        if (!words[0].isEmpty() && matches == 0) body.addView(GuideEntry.dimmed(a.label("Nothing matches your search.", 15, false, 16)));
    }

    // ---------- a written Info page ----------

    boolean spoilersShown; // a spoiler section stays folded until it is tapped open, as on the guide's page

    /** One section of a written Info page: its cards side by side when they are all short, else one under another. */
    int docSection(JSONObject sec, String[] words) {
        JSONArray cards = sec.optJSONArray("cards");
        List<JSONObject> shown = new ArrayList<>();
        boolean small = true;
        for (int i = 0; cards != null && i < cards.length(); i++) {
            JSONObject c = cards.optJSONObject(i);
            String text = c.toString();
            if (!matches(text.replaceAll("\"img\":\"[^\"]*\"", ""), words)) continue;
            shown.add(c);
            small &= text.length() < 900 && !text.contains("\"img\"") && !text.contains("\"table\"");
        }
        if (shown.isEmpty() && !words[0].isEmpty()) return 0;
        section(sec.optString("title"), sec.optBoolean("spoiler") ? "spoilers" : "");
        if (sec.optBoolean("spoiler") && !spoilersShown && words[0].isEmpty()) {
            Button open = a.button("⚠ Contains spoilers — tap to reveal");
            open.setOnClickListener(v -> { spoilersShown = true; refresh(); });
            body.addView(open);
            return 0;
        }
        ViewGroup into = small ? new FiltersScreen.Flow(a, a.dp(8)) : body;
        for (JSONObject c : shown) {
            View card = docCard(c, small);
            if (!small) {
                LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(MATCH, WRAP);
                lp.bottomMargin = a.dp(8);
                into.addView(card, lp);
            } else into.addView(card);
        }
        if (small) body.addView(into);
        return shown.size();
    }

    View docCard(JSONObject c, boolean small) {
        LinearLayout card = a.vbox();
        card.setBackground(a.rounded(DexScreen.TILE, 6));
        card.setPadding(a.dp(14), a.dp(10), a.dp(14), a.dp(10));
        if (!c.optString("title").isEmpty()) {
            TextView t = a.label(c.optString("title"), 17, true, 0);
            t.setTextColor(DexScreen.WHITE);
            card.addView(t);
        }
        if (!c.optString("sub").isEmpty()) {
            TextView t = a.label(c.optString("sub"), 14, true, 2);
            t.setTextColor(MainActivity.ACCENT);
            card.addView(t);
        }
        JSONArray blocks = c.optJSONArray("blocks");
        for (int i = 0; blocks != null && i < blocks.length(); i++) {
            JSONObject b = blocks.optJSONObject(i);
            if (b.has("img")) docImage(card, b); // before "h": a picture's "h" is its height
            else if (b.has("p")) card.addView(a.label(b.optString("p"), 15, false, 6));
            else if (b.has("h")) {
                TextView h = a.label(b.optString("h"), 15, true, 10);
                h.setTextColor(MainActivity.ACCENT);
                card.addView(h);
            } else if (b.has("ul")) {
                JSONArray ul = b.optJSONArray("ul");
                // a long index (the map's numbered places) flows in columns; a list of points reads down
                ViewGroup list = b.optBoolean("ix") ? new FiltersScreen.Flow(a, 0) : card;
                for (int k = 0; k < ul.length(); k++) {
                    TextView t = a.label((b.optBoolean("ix") ? "" : "•  ") + ul.optString(k), 15, false, 0);
                    t.setPadding(0, a.dp(3), a.dp(12), a.dp(3));
                    if (b.optBoolean("ix")) t.setWidth(a.dp(260));
                    list.addView(t);
                }
                if (list != card) card.addView(list);
            } else if (b.has("table")) docTable(card, b);
        }
        if (small) { // cards side by side are all one width, their text wrapping inside it, like the guide's grid
            card.setMinimumWidth(a.dp(SMALL_DP));
            for (int i = 0; i < card.getChildCount(); i++)
                if (card.getChildAt(i) instanceof TextView) ((TextView) card.getChildAt(i)).setMaxWidth(a.dp(SMALL_DP - 28));
        }
        return card;
    }

    void docTable(LinearLayout card, JSONObject b) {
        JSONArray head = b.optJSONArray("head"), rows = b.optJSONArray("table");
        int cols = head != null && head.length() > 0 ? head.length() : rows.length() > 0 ? rows.optJSONArray(0).length() : 1;
        float[] w = new float[cols];
        java.util.Arrays.fill(w, 1f);
        if (head != null && head.length() > 0) {
            String[] h = new String[cols];
            for (int i = 0; i < cols; i++) h[i] = head.optString(i);
            card.addView(head(w, h));
        }
        for (int r = 0; r < rows.length(); r++) {
            JSONArray row = rows.optJSONArray(r);
            LinearLayout line = a.hbox();
            line.setPadding(a.dp(12), a.dp(6), a.dp(12), a.dp(6));
            line.setBackground(new DexScreen.RowRule(a.dp(12), a.dp(1)));
            for (int i = 0; i < cols; i++) {
                Object cell = i < row.length() ? row.opt(i) : "";
                TextView t;
                if (cell instanceof JSONObject) { // a move the guide links: it opens what the move does
                    JSONObject o = (JSONObject) cell;
                    Dex.Move mv = dex.move(o.optString("move"));
                    t = a.label(o.optString("t"), 15, true, 0);
                    if (mv != null) { colorType(t, mv.type); t.setOnClickListener(v -> GuideEntry.showMove(a, mv)); }
                } else t = a.label(String.valueOf(cell), 15, i == 0, 0);
                t.setPadding(0, 0, a.dp(8), 0);
                line.addView(t, new LinearLayout.LayoutParams(0, WRAP, w[i]));
            }
            card.addView(line);
        }
    }

    /** A picture from the page, as wide as the card allows; big ones are decoded at a size the screen can show. */
    void docImage(LinearLayout card, JSONObject b) {
        int w = b.optInt("w"), h = b.optInt("h");
        android.graphics.BitmapFactory.Options o = new android.graphics.BitmapFactory.Options();
        o.inSampleSize = 1;
        while (w / (o.inSampleSize * 2) >= 1000) o.inSampleSize *= 2;
        try (java.io.InputStream in = dex.assets.open(b.optString("img"))) {
            android.graphics.Bitmap bm = android.graphics.BitmapFactory.decodeStream(in, null, o);
            if (bm == null) return;
            ImageView img = new ImageView(a);
            img.setImageBitmap(bm);
            img.setAdjustViewBounds(true);
            img.setScaleType(ImageView.ScaleType.FIT_START);
            img.setPadding(0, a.dp(8), 0, a.dp(4));
            int maxW = Math.min(a.dp(w < 100 ? w * 2 : 900), a.getResources().getDisplayMetrics().widthPixels);
            img.setMaxWidth(maxW);
            card.addView(img, new LinearLayout.LayoutParams(WRAP, WRAP));
        } catch (java.io.IOException e) {
            // a picture that didn't come with the pack: leave it out
        }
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
