package local.thor.mmochecklist;

import android.app.AlertDialog;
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

import org.json.JSONArray;

import java.util.ArrayList;
import java.util.List;
import java.util.Locale;

/**
 * A guide's Items: its categories in its own order, each item with its icon; tap one for what it does and every
 * place it is found (Ground item, Hidden item, Shop...). The search looks in names, descriptions and places, as the
 * guide's own does.
 */
final class ItemsScreen {
    static final int MATCH = ViewGroup.LayoutParams.MATCH_PARENT, WRAP = ViewGroup.LayoutParams.WRAP_CONTENT;

    final Base a;
    final Dex dex;
    final LinearLayout root;
    ListView list; // not final: the Jump button's menu refers to it before the constructor sets it
    final EditText search;
    final TextView count;
    final List<String> categories;
    final List<Dex.Item> all;
    final List<Object> lines = new ArrayList<>(); // a category name (String) or an item

    ItemsScreen(Base a, Dex dex) {
        this.a = a;
        this.dex = dex;
        categories = dex.itemCategories();
        all = dex.items();
        root = a.vbox();
        LinearLayout bar = a.hbox();
        bar.setGravity(Gravity.CENTER_VERTICAL);
        bar.setPadding(a.dp(16), a.dp(6), a.dp(8), a.dp(6));
        bar.setBackgroundColor(MainActivity.BAR);
        search = new EditText(a);
        search.setHint(placesListed(all) ? "Search items or areas" : "Search items");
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
        count = a.label("", 13, false, 0);
        count.setAlpha(0.6f);
        count.setPadding(a.dp(8), 0, a.dp(8), 0);
        bar.addView(count);
        Button jump = a.button("Jump to category ▾");
        jump.setOnClickListener(v -> {
            PopupMenu menu = new PopupMenu(a, jump);
            for (int i = 0; i < categories.size(); i++) menu.getMenu().add(0, i, i, categories.get(i));
            menu.setOnMenuItemClickListener(item -> {
                int at = lines.indexOf(categories.get(item.getItemId()));
                if (at >= 0) this.list.setSelection(at); else a.toast("Nothing in " + categories.get(item.getItemId()) + " matches your search");
                return true;
            });
            menu.show();
        });
        bar.addView(jump);
        root.addView(bar);

        list = new ListView(a);
        list.setDivider(null);
        list.setPadding(a.dp(6), 0, a.dp(6), a.dp(12));
        list.setClipToPadding(false);
        list.setAdapter(new Adapter());
        list.setOnItemClickListener((p, v, pos, id) -> { if (lines.get(pos) instanceof Dex.Item) show(a, dex, (Dex.Item) lines.get(pos)); });
        root.addView(list, new LinearLayout.LayoutParams(MATCH, 0, 1));
        refresh();
    }

    void refresh() {
        String[] terms = search.getText().toString().toLowerCase(Locale.US).trim().split("\\s+");
        lines.clear();
        int n = 0;
        for (int c = 0; c < categories.size(); c++) {
            boolean head = false;
            for (Dex.Item it : all) {
                if (it.category != c || !matches(it, terms)) continue;
                if (!head) { lines.add(categories.get(c)); head = true; }
                lines.add(it);
                n++;
            }
        }
        count.setText(n + (n == 1 ? " item" : " items"));
        ((BaseAdapter) list.getAdapter()).notifyDataSetChanged();
    }

    boolean matches(Dex.Item it, String[] terms) {
        String text = (it.name + " " + it.description + " " + it.places).toLowerCase(Locale.US);
        for (String t : terms) if (!t.isEmpty() && !text.contains(t)) return false;
        return true;
    }

    /** One item: what it does, its price, and every place it is found. */
    static void show(Base a, Dex dex, Dex.Item it) {
        LinearLayout box = a.vbox();
        box.setPadding(a.dp(20), a.dp(12), a.dp(20), a.dp(4));
        box.addView(a.label(it.description == null ? "" : it.description, 15, false, 0));
        if (it.price > 0) box.addView(GuideEntry.dimmed(a.label("Price ¥" + String.format(Locale.US, "%,d", it.price), 14, false, 8)));
        Dex.Move mv = it.move == null ? null : dex.move(it.move);
        if (mv != null) { // a TM or HM: the move it teaches, as the guide's item page shows it
            TextView head = a.label("MOVE TAUGHT", 14, true, 12);
            head.setTextColor(MainActivity.ACCENT);
            box.addView(head);
            TextView name = a.label(mv.name + "  ·  " + GuideEntry.cap(mv.type) + " · " + GuideEntry.kind(mv.kind), 15, true, 0);
            name.setTextColor(MainActivity.ACCENT);
            name.setOnClickListener(v -> GuideEntry.showMove(a, mv));
            box.addView(name);
            box.addView(GuideEntry.dimmed(a.label("Power " + mv.power + " · Accuracy " + mv.accuracy + " · PP " + mv.pp, 14, false, 0)));
        }
        if (it.places == null) { // a guide with no places at all (PokeMMO): left out, as a missing price is
            dialog(a, dex, it, box);
            return;
        }
        TextView where = a.label("WHERE TO FIND IT", 14, true, 12);
        where.setTextColor(MainActivity.ACCENT);
        box.addView(where);
        try {
            JSONArray places = new JSONArray(it.places);
            if (places.length() == 0) box.addView(GuideEntry.dimmed(a.label("Not listed.", 14, false, 0)));
            for (int i = 0; i < places.length(); i++) {
                JSONArray p = places.getJSONArray(i);
                String note = p.optString(2);
                LinearLayout row = a.hbox();
                row.setPadding(0, a.dp(3), 0, a.dp(3));
                row.addView(a.label(p.optString(0), 15, false, 0), new LinearLayout.LayoutParams(0, WRAP, 1));
                row.addView(GuideEntry.dimmed(a.label(p.optString(1) + (note.isEmpty() ? "" : " " + note), 14, false, 0)));
                box.addView(row);
            }
        } catch (org.json.JSONException e) {
            box.addView(GuideEntry.dimmed(a.label("Not listed.", 14, false, 0)));
        }
        dialog(a, dex, it, box);
    }

    static boolean placesListed(List<Dex.Item> items) {
        for (Dex.Item it : items) if (it.places != null) return true;
        return items.isEmpty();
    }

    static void dialog(Base a, Dex dex, Dex.Item it, LinearLayout box) {
        android.widget.ScrollView scroll = new android.widget.ScrollView(a);
        scroll.addView(box);
        new AlertDialog.Builder(a).setTitle(it.name).setIcon(new android.graphics.drawable.BitmapDrawable(a.getResources(), dex.itemIcon(it)))
                .setView(scroll).setPositiveButton("OK", null).show();
    }

    TextView dim(TextView t) { t.setAlpha(0.6f); return t; }

    final class Adapter extends BaseAdapter {
        public int getCount() { return lines.size(); }
        public Object getItem(int i) { return lines.get(i); }
        public long getItemId(int i) { return i; }
        @Override public int getViewTypeCount() { return 2; }
        @Override public int getItemViewType(int i) { return lines.get(i) instanceof String ? 0 : 1; }
        @Override public boolean isEnabled(int i) { return lines.get(i) instanceof Dex.Item; }

        public View getView(int i, View reuse, ViewGroup parent) {
            Object line = lines.get(i);
            if (line instanceof String) {
                TextView t = reuse != null ? (TextView) reuse : a.label("", 18, true, 0);
                t.setTextColor(MainActivity.ACCENT);
                t.setPadding(a.dp(8), a.dp(16), a.dp(8), a.dp(4));
                t.setText(((String) line).toUpperCase(Locale.US));
                return t;
            }
            Dex.Item it = (Dex.Item) line;
            LinearLayout box = (LinearLayout) reuse;
            if (box == null) {
                box = a.hbox();
                box.setGravity(Gravity.CENTER_VERTICAL);
                box.setPadding(a.dp(6), a.dp(4), a.dp(10), a.dp(4));
                box.setBackground(a.rounded(DexScreen.TILE, 4)); // the same tile as in the Pokédex list
                box.addView(new ImageView(a), new LinearLayout.LayoutParams(a.dp(40), a.dp(40)));
                TextView name = a.label("", 16, true, 0);
                name.setTextColor(DexScreen.WHITE);
                name.setPadding(a.dp(8), 0, a.dp(8), 0);
                box.addView(name, new LinearLayout.LayoutParams(a.dp(200), WRAP));
                TextView desc = a.label("", 13, false, 0);
                desc.setAlpha(0.6f);
                desc.setSingleLine();
                desc.setEllipsize(android.text.TextUtils.TruncateAt.END);
                box.addView(desc, new LinearLayout.LayoutParams(0, WRAP, 1));
            }
            ((ImageView) box.getChildAt(0)).setImageBitmap(dex.itemIcon(it));
            ((TextView) box.getChildAt(1)).setText(it.name);
            ((TextView) box.getChildAt(2)).setText(it.description);
            return box;
        }
    }
}
