package local.thor.mmochecklist;

import android.content.Context;
import android.graphics.Canvas;
import android.graphics.Rect;
import android.graphics.Paint;
import android.graphics.drawable.Drawable;
import android.graphics.drawable.GradientDrawable;
import android.text.Editable;
import android.text.InputType;
import android.text.TextWatcher;
import android.view.GestureDetector;
import android.view.Gravity;
import android.view.MotionEvent;
import android.view.View;
import android.view.ViewGroup;
import android.view.inputmethod.EditorInfo;
import android.widget.BaseAdapter;
import android.widget.Button;
import android.widget.EditText;
import android.widget.FrameLayout;
import android.widget.Gallery;
import android.widget.GridView;
import android.widget.ImageView;
import android.widget.LinearLayout;
import android.widget.ListView;
import android.widget.SeekBar;
import android.widget.TextView;

import java.util.ArrayList;
import java.util.HashMap;
import java.util.List;
import java.util.Locale;
import java.util.Map;

/** The Pokédex tab: a list or carousel of tiles, and one Pokémon's full-screen entry. */
final class DexScreen {
    static final String[] BALLS = {"Poké Ball", "Great Ball", "Ultra Ball", "Bis Ball", "Velox Ball"};
    static final double[] BALL_RATE = {1, 1.5, 2, 2.5, 5};
    static final int TILE = 0xFF3A3A3A, WHITE = 0xFFFFFFFF, MATCH = ViewGroup.LayoutParams.MATCH_PARENT, WRAP = ViewGroup.LayoutParams.WRAP_CONTENT;
    static final Map<String, Integer> TYPE_COLOR = new HashMap<>();
    static {
        String[] names = {"Normal", "Fire", "Water", "Grass", "Electric", "Ice", "Fighting", "Poison", "Ground", "Flying",
                "Psychic", "Bug", "Rock", "Ghost", "Dragon", "Dark", "Steel", "Fairy"};
        int[] colors = {0xFF8E8D68, 0xFFEE8130, 0xFF4F86E0, 0xFF5FA83C, 0xFFD9B320, 0xFF6FBFBC, 0xFFC22E28, 0xFFA33EA1, 0xFFB8974B, 0xFF8E7BD8,
                0xFFE84C7F, 0xFF8C9C16, 0xFF9F8C32, 0xFF735797, 0xFF6F35FC, 0xFF705746, 0xFF8E8EA8, 0xFFD685AD};
        for (int i = 0; i < names.length; i++) TYPE_COLOR.put(names[i], colors[i]);
    }

    final Base a;
    final Dex dex;
    final FrameLayout root;
    final List<Dex.Mon> shown = new ArrayList<>();
    final View browse;
    final EditText search;
    View entry, carouselCol;
    Dex.Mon openMon;
    // How this screen behaves as a pane on the top screen (all off in the Pokédex tab):
    interface Target { void open(Dex.Mon m); }
    Target target;       // tapping a tile opens the entry in another pane instead of here
    boolean entryOnly;   // no list of its own: it only ever shows the entry another pane asks for
    boolean wide;        // room to show catch rates and locations side by side
    String scopeKey;     // list only the Pokémon at this place (the "Here" pane)
    Target onOpened;     // told which Pokémon's entry this pane has just opened
    Dex.Mon picked;      // the tile to mark: the Pokémon another pane is showing
    final List<Dex.Row> placeRows = new ArrayList<>(); // a scoped pane lists encounters, not Pokédex tiles
    ListView placeList;
    View placeCol;
    BaseAdapter placeAdapter;
    TextView scopeTitle, hint;
    ListView entryList;  // the locations list of the open entry, for the top screen's d-pad
    String focusKey; // the place an entry was opened for: its rows are tinted and scrolled to
    FrameLayout holder;
    GridView grid;
    Gallery gallery;
    SeekBar jump;
    TextView jumpFirst, jumpLast, empty;
    Button listBtn, carouselBtn;
    int open = -1; // index into shown of the entry on screen, -1 while browsing
    boolean catchTab;
    GuideEntry guide;    // a guide's entry, when the game has full entries
    static final String[] SORTS = {"Dex number", "Name", "Total (BST)", "HP", "Attack", "Defense", "Sp. Atk", "Sp. Def", "Speed"};
    static int sort;         // a guide's list order: an index into SORTS
    static boolean sortDown; // 9 → 1
    Button sortBtn, sortDir;

    final int columns;

    DexScreen(Base a, Dex dex, int columns) {
        this.a = a;
        this.dex = dex;
        this.columns = columns;
        shown.addAll(dex.matching(a.filters));
        root = new FrameLayout(a);
        search = new EditText(a);
        browse = buildBrowse();
        root.addView(browse);
    }

    /** Makes this the "Here" pane: only the Pokémon at one place, under a title instead of the search box. */
    void setScope(String title, String locKey) {
        scopeKey = locKey == null ? "" : locKey; // "" lists nothing: a place the map has no encounters for
        scopeTitle.setText(title);
        scopeTitle.setVisibility(View.VISIBLE);
        search.setVisibility(View.GONE);
        for (View v : new View[]{listBtn, carouselBtn, grid, carouselCol, sortBtn, sortDir}) if (v != null) v.setVisibility(View.GONE); // sorts: a guide's
        empty.setText(locKey == null ? "No wild Pokémon are listed for this place." : "No Pokémon here match your filters.");
        refresh();
    }

    /** Makes this an entry-only pane, showing a hint until another pane picks a Pokémon. */
    void setEntryOnly(String hintText) {
        entryOnly = true;
        browse.setVisibility(View.GONE);
        hint = dim(a.label(hintText, 16, false, 0));
        hint.setPadding(a.dp(16), a.dp(16), a.dp(16), 0);
        root.addView(hint);
    }

    /** True if Back closed an open entry. */
    boolean back() {
        if (open < 0 || entryOnly) return false;
        open = -1;
        openMon = null;
        focusKey = null;
        root.removeView(entry);
        entry = null;
        browse.setVisibility(View.VISIBLE);
        return true;
    }

    // ---------- browsing: list or carousel ----------

    View buildBrowse() {
        LinearLayout col = a.vbox();
        LinearLayout bar = a.hbox();
        bar.setGravity(Gravity.CENTER_VERTICAL);
        bar.setPadding(a.dp(16), a.dp(6), a.dp(8), a.dp(6));
        bar.setBackgroundColor(MainActivity.BAR);
        search.setHint(dex.hasInfo() ? "Search by name, type or ability" : "Search name"); // a guide's search covers all three
        search.setSingleLine();
        search.setInputType(InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_FLAG_NO_SUGGESTIONS);
        // landscape keyboards otherwise go full-screen and hide the app
        search.setImeOptions(EditorInfo.IME_FLAG_NO_EXTRACT_UI | EditorInfo.IME_ACTION_DONE);
        search.addTextChangedListener(new TextWatcher() {
            public void beforeTextChanged(CharSequence s, int i, int j, int k) { }
            public void onTextChanged(CharSequence s, int i, int j, int k) { }
            public void afterTextChanged(Editable s) {
                if (s.toString().equals(a.filters.name)) return;
                a.filters.name = s.toString(); // the search box is the shared name filter
                a.filtersChanged();
                refresh();
            }
        });
        bar.addView(search, new LinearLayout.LayoutParams(0, WRAP, 1));
        scopeTitle = a.label("", 15, true, 0);
        scopeTitle.setTextColor(MainActivity.ACCENT);
        scopeTitle.setVisibility(View.GONE);
        bar.addView(scopeTitle, new LinearLayout.LayoutParams(0, WRAP, 1));
        if (dex.hasInfo()) { // the guide's own sorts
            sortBtn = a.button("Sort: " + SORTS[sort] + " ▾");
            sortBtn.setOnClickListener(v -> {
                android.widget.PopupMenu menu = new android.widget.PopupMenu(a, sortBtn);
                for (int i = 0; i < SORTS.length; i++) menu.getMenu().add(0, i, i, SORTS[i]);
                menu.setOnMenuItemClickListener(item -> { sort = item.getItemId(); sortBtn.setText("Sort: " + SORTS[sort] + " ▾"); refresh(); return true; });
                menu.show();
            });
            sortDir = a.button(sortDown ? "9 → 1" : "1 → 9");
            sortDir.setOnClickListener(v -> { sortDown = !sortDown; sortDir.setText(sortDown ? "9 → 1" : "1 → 9"); refresh(); });
            bar.addView(sortBtn);
            bar.addView(sortDir);
        }
        listBtn = a.button("List");
        carouselBtn = a.button("Carousel");
        listBtn.setOnClickListener(v -> setCarousel(false));
        carouselBtn.setOnClickListener(v -> setCarousel(true));
        bar.addView(listBtn);
        bar.addView(carouselBtn);
        a.addPaneButtons(bar, this);
        col.addView(bar);

        holder = new FrameLayout(a);
        col.addView(holder, new LinearLayout.LayoutParams(MATCH, 0, 1));

        grid = new GridView(a);
        grid.setNumColumns(columns);
        grid.setHorizontalSpacing(a.dp(7));
        grid.setVerticalSpacing(a.dp(7));
        grid.setPadding(a.dp(6), a.dp(8), a.dp(6), a.dp(8));
        grid.setClipToPadding(false);
        grid.setAdapter(new MonAdapter(false));
        grid.setOnItemClickListener((p, v, pos, id) -> pick(pos));

        gallery = new Gallery(a);
        gallery.setSpacing(a.dp(10));
        gallery.setUnselectedAlpha(1f);
        gallery.setAdapter(new MonAdapter(true));
        gallery.setOnItemClickListener((p, v, pos, id) -> pick(pos));
        gallery.setOnItemSelectedListener(new android.widget.AdapterView.OnItemSelectedListener() {
            public void onItemSelected(android.widget.AdapterView<?> p, View v, int pos, long id) { jump.setProgress(pos); }
            public void onNothingSelected(android.widget.AdapterView<?> p) { }
        });
        jump = new SeekBar(a);
        jump.setThumbTintList(android.content.res.ColorStateList.valueOf(MainActivity.ACCENT));
        jump.setProgressTintList(android.content.res.ColorStateList.valueOf(MainActivity.ACCENT));
        jump.setOnSeekBarChangeListener(new SeekBar.OnSeekBarChangeListener() {
            public void onProgressChanged(SeekBar s, int p, boolean fromUser) { if (fromUser && p < shown.size()) gallery.setSelection(p); }
            public void onStartTrackingTouch(SeekBar s) { }
            public void onStopTrackingTouch(SeekBar s) { }
        });
        jumpFirst = dim(a.label("", 13, false, 0));
        jumpLast = dim(a.label("", 13, false, 0));
        empty = dim(a.label("No Pokémon match your filters.", 16, false, 0));
        empty.setPadding(a.dp(16), a.dp(16), a.dp(16), 0);

        LinearLayout car = a.vbox();
        car.addView(gallery, new LinearLayout.LayoutParams(MATCH, 0, 1));
        LinearLayout row = a.hbox();
        row.setGravity(Gravity.CENTER_VERTICAL);
        row.setPadding(a.dp(16), a.dp(4), a.dp(16), a.dp(12));
        row.addView(jumpFirst);
        row.addView(jump, new LinearLayout.LayoutParams(0, WRAP, 1));
        row.addView(jumpLast);
        car.addView(row);
        carouselCol = car;
        // Everything here is hidden and shown, never removed and re-added: a list that has been taken off
        // screen and put back ignores taps until its next layout.
        holder.addView(grid);
        holder.addView(carouselCol);
        holder.addView(empty);
        holder.addView(placeCol = buildPlaceList());

        setCarousel(a.prefs.getBoolean("dexCarousel", false));
        return col;
    }

    void setCarousel(boolean on) {
        a.prefs.edit().putBoolean("dexCarousel", on).apply();
        a.toggle(listBtn, !on);
        a.toggle(carouselBtn, on);
        grid.setVisibility(on ? View.GONE : View.VISIBLE);
        carouselCol.setVisibility(on ? View.VISIBLE : View.GONE);
        refresh();
    }

    /** Called whenever the filters may have changed, and when the tab is shown. */
    void refresh() {
        if (!search.getText().toString().equals(a.filters.name)) search.setText(a.filters.name);
        shown.clear();
        shown.addAll(scopeKey != null ? dex.monsAt(scopeKey, a.filters) : dex.matching(a.filters));
        if (dex.hasInfo() && scopeKey == null) sortShown();
        if (openMon != null) { // an entry is open: keep it if its Pokémon still passes the filters
            int at = shown.indexOf(openMon);
            if (at >= 0) openEntry(at); else back();
        }
        ((BaseAdapter) grid.getAdapter()).notifyDataSetChanged();
        ((BaseAdapter) gallery.getAdapter()).notifyDataSetChanged();
        boolean none = shown.isEmpty();
        if (scopeKey != null) {
            placeRows.clear();
            placeRows.addAll(dex.rowsAt(scopeKey, a.filters));
            placeAdapter.notifyDataSetChanged();
            placeCol.setVisibility(none ? View.GONE : View.VISIBLE);
        }
        empty.setVisibility(none ? View.VISIBLE : View.GONE);
        jump.setMax(Math.max(0, shown.size() - 1));
        jumpFirst.setText(none ? "" : Dex.number(shown.get(0).num));
        jumpLast.setText(none ? "" : Dex.number(shown.get(shown.size() - 1).num));
    }

    /** A guide's list in the order picked: number, name, base stat total or one base stat. */
    void sortShown() {
        java.util.Comparator<Dex.Mon> by = sort == 0 ? java.util.Comparator.comparingInt(m -> m.num <= 0 ? Integer.MAX_VALUE : m.num)
                : sort == 1 ? java.util.Comparator.comparing(m -> m.name.toLowerCase(java.util.Locale.US))
                : sort == 2 ? java.util.Comparator.comparingInt(Dex.Mon::total)
                : java.util.Comparator.comparingInt(m -> m.stats == null ? 0 : m.stats[sort - 3]);
        if (sortDown) by = by.reversed();
        java.util.Collections.sort(shown, by);
    }

    static final int CHANCE_DP = 64; // width of each time-of-day column in a scoped pane

    /** How and at what level a row's Pokémon is met, with its season unless one season is already picked. */
    static String how(Dex.Row r, Filters f) {
        String season = f.season.active() || r.season.equals("Any") ? "" : " · " + r.season;
        return r.methodLabel() + " · Lv " + Dex.levels(r.min, r.max) + season;
    }

    /** A scoped pane's list: one row per encounter at the place, with its chance by time of day. */
    View buildPlaceList() {
        LinearLayout col = a.vbox();
        LinearLayout head = a.hbox();
        head.setPadding(a.dp(12), a.dp(8), a.dp(12), a.dp(4));
        head.addView(new View(a), new LinearLayout.LayoutParams(0, 0, 1));
        String[] times = Base.game.builtIn() ? new String[]{"Morning", "Day", "Night"} : GuideEntry.columns();
        for (String s : times) {
            TextView t = a.label(s, 13, true, 0);
            t.setAlpha(0.7f); // as the entry's table headings
            head.addView(t, new LinearLayout.LayoutParams(a.dp(CHANCE_DP), WRAP));
        }
        col.addView(head);
        placeList = new ListView(a);
        placeList.setDivider(new android.graphics.drawable.ColorDrawable(0x00000000)); // a gap between the tiles
        placeList.setDividerHeight(a.dp(5));
        placeList.setPadding(a.dp(6), 0, a.dp(6), a.dp(8));
        placeList.setClipToPadding(false);
        placeList.addFooterView(dim(a.label("Tap a Pokémon to open its entry in this pane.", 13, false, 6)), null, false);
        placeAdapter = new BaseAdapter() {
            public int getCount() { return placeRows.size(); }
            public Object getItem(int i) { return placeRows.get(i); }
            public long getItemId(int i) { return i; }
            public View getView(int i, View reuse, ViewGroup parent) {
                LinearLayout box = (LinearLayout) reuse;
                if (box == null) {
                    box = a.hbox();
                    box.setGravity(Gravity.CENTER_VERTICAL);
                    box.setPadding(a.dp(6), a.dp(6), a.dp(6), a.dp(6));
                    box.setBackground(rounded(TILE, 4)); // the same tile as in the Pokédex list
                    box.addView(new ImageView(a), new LinearLayout.LayoutParams(a.dp(48), a.dp(48)));
                    LinearLayout text = a.vbox();
                    text.setPadding(a.dp(8), 0, 0, 0);
                    TextView name = a.label("", 18, true, 0);
                    name.setTextColor(WHITE);
                    text.addView(name);
                    text.addView(dim(a.label("", 13, false, 0)));
                    box.addView(text, new LinearLayout.LayoutParams(0, WRAP, 1));
                    for (int k = 0; k < times.length; k++) box.addView(a.label("", 15, false, 0), new LinearLayout.LayoutParams(a.dp(CHANCE_DP), WRAP));
                }
                Dex.Row r = placeRows.get(i);
                Dex.Mon m = dex.mon(r.mon);
                ((ImageView) box.getChildAt(0)).setImageBitmap(dex.sprite(m));
                LinearLayout text = (LinearLayout) box.getChildAt(1);
                ((TextView) text.getChildAt(0)).setText(m.name);
                ((TextView) text.getChildAt(1)).setText(how(r, a.filters));
                for (int k = 0; k < times.length; k++) ((TextView) box.getChildAt(2 + k)).setText(r.at(times[k]));
                return box;
            }
        };
        placeList.setAdapter(placeAdapter);
        placeList.setOnItemClickListener((p, v, pos, id) -> { if (pos < placeRows.size()) pick(shown.indexOf(dex.mon(placeRows.get(pos).mon))); });
        col.addView(placeList, new LinearLayout.LayoutParams(MATCH, 0, 1));
        col.setVisibility(View.GONE);
        return col;
    }

    /** Marks the tile of the Pokémon another pane is showing. */
    void mark(Dex.Mon m) {
        picked = m;
        ((BaseAdapter) grid.getAdapter()).notifyDataSetChanged();
    }

    /** One adapter for both views: small tiles in the list, large cards in the carousel. */
    final class MonAdapter extends BaseAdapter {
        final boolean card;
        MonAdapter(boolean card) { this.card = card; }
        public int getCount() { return shown.size(); }
        public Object getItem(int i) { return shown.get(i); }
        public long getItemId(int i) { return shown.get(i).id; }

        public View getView(int i, View reuse, ViewGroup parent) {
            LinearLayout box = (LinearLayout) reuse;
            if (box == null) {
                box = card ? a.vbox() : a.hbox();
                box.setGravity(card ? Gravity.CENTER_HORIZONTAL : Gravity.CENTER_VERTICAL);
                box.setBackground(rounded(TILE, 4));
                ImageView img = new ImageView(a);
                LinearLayout info = a.vbox();
                info.setGravity(card ? Gravity.CENTER_HORIZONTAL : Gravity.START);
                TextView name = a.label("", card ? 20 : 18, true, 0);
                name.setTextColor(WHITE);
                TextView num = dim(a.label("", 13, false, 0));
                LinearLayout types = a.hbox();
                if (card) {
                    box.setPadding(a.dp(8), a.dp(16), a.dp(8), a.dp(16));
                    box.addView(img, new LinearLayout.LayoutParams(a.dp(104), a.dp(104)));
                    info.setPadding(0, a.dp(8), 0, 0);
                    info.addView(name);
                    info.addView(num);
                    box.addView(info, new LinearLayout.LayoutParams(MATCH, WRAP));
                    box.setLayoutParams(new Gallery.LayoutParams(a.dp(139), WRAP));
                } else {
                    box.setPadding(a.dp(6), a.dp(6), a.dp(6), a.dp(6));
                    box.addView(img, new LinearLayout.LayoutParams(a.dp(48), a.dp(48)));
                    info.setPadding(a.dp(8), 0, 0, 0);
                    info.addView(name); // a tile's number rides on the end of its name (see below)
                    // the rest of the tile's width: left to wrap, the name row shrank to the width of the type chips
                    box.addView(info, new LinearLayout.LayoutParams(0, WRAP, 1));
                }
                types.setPadding(0, a.dp(4), 0, 0);
                info.addView(types, new LinearLayout.LayoutParams(WRAP, WRAP));
                if (card) { name.setGravity(Gravity.CENTER_HORIZONTAL); num.setGravity(Gravity.CENTER_HORIZONTAL); }
                box.setTag(new Object[]{img, name, num, types, null}); // [4]: set while the tile is drawn as the picked one
            }
            Object[] t = (Object[]) box.getTag();
            Dex.Mon m = shown.get(i);
            // narrow tiles wrap some names onto two lines; one height for all, or a row gets dead strips under its short tiles
            if (!card) box.setMinimumHeight(grid.getColumnWidth() < a.dp(215) ? a.dp(76) : 0);
            if (!card && (m == picked) != (t[4] != null)) { // only when it changes: 720 tiles scroll through here
                GradientDrawable bg = rounded(m == picked ? MainActivity.PICKED : TILE, 4);
                if (m == picked) bg.setStroke(a.dp(2), MainActivity.ACCENT);
                box.setBackground(bg);
                t[4] = m == picked ? Boolean.TRUE : null;
            }
            ((ImageView) t[0]).setImageBitmap(dex.sprite(m));
            if (card) {
                ((TextView) t[1]).setText(m.name);
                ((TextView) t[2]).setText(Dex.number(m.num));
            } else { // one piece of text, so a narrow tile wraps it as text and never squeezes the number
                android.text.SpannableString text = new android.text.SpannableString(m.name + "  " + Dex.number(m.num));
                int from = m.name.length();
                text.setSpan(new android.text.style.RelativeSizeSpan(0.72f), from, text.length(), 0);
                text.setSpan(new android.text.style.ForegroundColorSpan(0x99E6E6E6), from, text.length(), 0);
                ((TextView) t[1]).setText(text);
            }
            fillTypes((LinearLayout) t[3], m);
            return box;
        }
    }

    // ---------- one Pokémon, full screen ----------

    /** A tile was tapped: open it here, or hand it to the pane that shows entries. */
    void pick(int index) {
        if (target != null) target.open(shown.get(index));
        else { focusKey = scopeKey; openEntry(index); }
    }

    /** Steps to the next or previous Pokémon while an entry is open. */
    void stepBy(int direction) {
        if (open < 0) return;
        focusKey = null;
        openEntry(open + direction);
    }

    /** From the map: open this Pokémon's entry at one place. */
    void openMon(Dex.Mon m, String locKey) {
        int at = shown.indexOf(m);
        if (at < 0) { a.toast(m.name + " is hidden by your filters"); return; }
        focusKey = locKey;
        catchTab = false;
        openEntry(at);
    }

    void openEntry(int index) {
        if (index < 0 || index >= shown.size()) return;
        open = index;
        openMon = shown.get(index);
        if (entry != null) root.removeView(entry);
        entry = buildEntry();
        browse.setVisibility(View.GONE);
        if (hint != null) hint.setVisibility(View.GONE);
        root.addView(entry);
        if (onOpened != null) onOpened.open(openMon);
    }

    View buildEntry() {
        Dex.Mon m = shown.get(open);
        LinearLayout col = a.vbox();

        LinearLayout bar = a.hbox();
        bar.setGravity(Gravity.CENTER_VERTICAL);
        bar.setPadding(a.dp(8), a.dp(6), a.dp(8), a.dp(6));
        bar.setBackgroundColor(MainActivity.BAR);
        Button back = a.button("‹ Back");
        back.setOnClickListener(v -> back());
        if (!entryOnly) bar.addView(back);
        bar.addView(new View(a), new LinearLayout.LayoutParams(0, 0, 1));
        if (open > 0) bar.addView(step(open - 1, true));
        if (open < shown.size() - 1) bar.addView(step(open + 1, false));
        a.addPaneButtons(bar, this);
        col.addView(bar);

        guide = dex.hasInfo() ? new GuideEntry(a, dex, this) : null;
        if (guide != null && !wide) { // laid out the way the game's guide lays it out
            col.addView(guide.view(m), new LinearLayout.LayoutParams(MATCH, 0, 1));
            SwipeFrame frame = new SwipeFrame(a, a.dp(80), dir -> { focusKey = null; openEntry(open + dir); });
            frame.addView(col);
            return frame;
        }
        LinearLayout head = a.hbox();
        head.setGravity(Gravity.CENTER_VERTICAL);
        head.setPadding(a.dp(12), a.dp(10), a.dp(12), a.dp(6));
        ImageView img = new ImageView(a);
        img.setImageBitmap(dex.sprite(m));
        head.addView(img, new LinearLayout.LayoutParams(a.dp(65), a.dp(65)));
        LinearLayout titles = a.vbox();
        titles.setPadding(a.dp(12), 0, 0, 0);
        TextView name = a.label(m.name, 26, true, 0);
        name.setTextColor(WHITE);
        titles.addView(name);
        titles.addView(dim(a.label(dex.ownNumbers() ? Base.game.name + " " + Dex.number(m.num) : Dex.dexLine(m.id, m.regional), 13, false, 0)));
        LinearLayout types = a.hbox();
        types.setPadding(0, a.dp(4), 0, 0);
        fillTypes(types, m);
        titles.addView(types);
        head.addView(titles, new LinearLayout.LayoutParams(0, WRAP, 1));
        Button onMap = a.button("Show on map");
        onMap.setOnClickListener(v -> a.showMonOnMap(m));
        if (dex.hasMaps()) head.addView(onMap);
        col.addView(head);

        if (wide) { // room for both: catch rates on the left, locations on the right
            LinearLayout both = a.hbox();
            LinearLayout left = a.vbox();
            LinearLayout right = a.vbox();
            left.addView(halfTitle("CATCH RATES"));
            left.addView(catchRates(m));
            right.addView(halfTitle("LOCATIONS"));
            right.addView(guide != null ? guide.places(m) : locations(m), new LinearLayout.LayoutParams(MATCH, 0, 1));
            android.widget.ScrollView leftScroll = new android.widget.ScrollView(a); // a guide's extra balls run past the bottom
            leftScroll.addView(left);
            both.addView(leftScroll, new LinearLayout.LayoutParams(0, MATCH, 2));
            both.addView(right, new LinearLayout.LayoutParams(0, MATCH, 3));
            col.addView(both, new LinearLayout.LayoutParams(MATCH, 0, 1));
        } else {
            LinearLayout tabs = a.hbox();
            tabs.setPadding(a.dp(12), 0, a.dp(12), 0);
            Button loc = a.button("Locations"), rates = a.button("Catch rates");
            a.toggle(loc, !catchTab);
            a.toggle(rates, catchTab);
            loc.setOnClickListener(v -> { catchTab = false; openEntry(open); });
            rates.setOnClickListener(v -> { catchTab = true; openEntry(open); });
            tabs.addView(loc);
            tabs.addView(rates);
            col.addView(tabs);
            col.addView(catchTab ? catchRates(m) : locations(m), new LinearLayout.LayoutParams(MATCH, 0, 1));
        }

        SwipeFrame frame = new SwipeFrame(a, a.dp(80), dir -> { focusKey = null; openEntry(open + dir); });
        frame.addView(col);
        return frame;
    }

    TextView halfTitle(String s) {
        TextView t = a.label(s, 15, true, 0);
        t.setTextColor(MainActivity.ACCENT);
        t.setPadding(a.dp(12), a.dp(6), a.dp(12), 0);
        return t;
    }

    Button step(int index, boolean previous) {
        Dex.Mon m = shown.get(index);
        Button b = a.button(previous ? "‹ " + Dex.number(m.num) + " " + m.name : Dex.number(m.num) + " " + m.name + " ›");
        b.setOnClickListener(v -> { focusKey = null; openEntry(index); });
        return b;
    }

    View locations(Dex.Mon m) {
        LinearLayout col = a.vbox();
        Filters.Group season = a.filters.season;
        LinearLayout chips = a.hbox();
        chips.setPadding(a.dp(12), a.dp(6), a.dp(12), a.dp(4));
        int picked = 0;
        for (String s : Filters.SEASONS) {
            if (season.get(s) == Filters.ONLY) picked++;
            TextView chip = a.chip(s, season.get(s)); // the shared season filter: it changes the map too
            chip.setOnClickListener(v -> { season.cycle(s); a.filtersChanged(); openEntry(open); });
            LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(WRAP, WRAP);
            lp.rightMargin = a.dp(5);
            chips.addView(chip, lp);
        }
        chips.setGravity(Gravity.CENTER_VERTICAL);
        chips.addView(new View(a), new LinearLayout.LayoutParams(0, 0, 1));
        Button now = a.button("Now"); // the same Now as on the Filters tab: the game's current time of day and season
        now.setOnClickListener(v -> { a.filters.now(System.currentTimeMillis()); a.filtersChanged(); openEntry(open); });
        chips.addView(now);
        col.addView(chips);

        List<Dex.Row> rows = dex.rowsFor(m, a.filters);
        if (rows.isEmpty()) {
            TextView none = dim(a.label(a.filters.activeCount() > 0 ? "Nothing matches your filters." : "Not found in the wild.", 16, false, 0));
            none.setPadding(a.dp(12), a.dp(12), a.dp(12), 0);
            col.addView(none);
            return col;
        }
        // with exactly one season picked every row is that season; otherwise each row says which season it is
        boolean showSeason = picked != 1;
        float[] w = showSeason ? new float[]{1.8f, 1.3f, 2.5f, 1.2f, 1.7f, 1.45f, 1f, 1f}
                : new float[]{1.9f, 1.4f, 3.2f, 1.3f, 1.5f, 1.05f, 1.05f};
        String[] heads = showSeason ? new String[]{"Type", "Region", "Location", "Levels", "Season", "Morning", "Day", "Night"}
                : new String[]{"Type", "Region", "Location", "Levels", "Morning", "Day", "Night"};
        col.addView(row(w, true, heads));
        ListView list = new ListView(a);
        entryList = list;
        list.setDivider(null); // ListView draws no dividers beside rows that can't be tapped, so each row draws its own rule
        list.setAdapter(new BaseAdapter() {
            public int getCount() { return rows.size(); }
            public Object getItem(int i) { return rows.get(i); }
            public long getItemId(int i) { return i; }
            public boolean isEnabled(int i) { return dex.placeFor(rows.get(i).locKey) != null; } // tappable when the map has the place
            public View getView(int i, View reuse, ViewGroup parent) {
                Dex.Row l = rows.get(i);
                LinearLayout r = reuse != null ? (LinearLayout) reuse : row(w, false, new String[w.length]);
                String lv = Dex.levels(l.min, l.max);
                String[] cells = showSeason ? new String[]{l.methodLabel(), l.region, l.place, lv, l.season, l.morning, l.day, l.night}
                        : new String[]{l.methodLabel(), l.region, l.place, lv, l.morning, l.day, l.night};
                for (int k = 0; k < cells.length; k++) ((TextView) r.getChildAt(k)).setText(cells[k]);
                boolean linked = isEnabled(i);
                TextView place = (TextView) r.getChildAt(2);
                place.setPadding(0, 0, a.dp(6), 0); // a wrapped name keeps clear of the next column
                place.setText(linked ? l.place + "\u00A0›" : l.place); // a link to the map, where the map has this place
                place.setTextColor(linked ? MainActivity.ACCENT : ((TextView) r.getChildAt(0)).getCurrentTextColor()); // else the same as its neighbours
                ((RowRule) r.getBackground()).tinted = Dex.inPlaces(focusKey, l.locKey);
                r.invalidate();
                return r;
            }
        });
        list.setOnItemClickListener((p, v, pos, id) -> a.openOnMap(dex.placeFor(rows.get(pos).locKey)));
        if (focusKey != null) for (int i = 0; i < rows.size(); i++) if (Dex.inPlaces(focusKey, rows.get(i).locKey)) { list.setSelection(i); break; }
        col.addView(list, new LinearLayout.LayoutParams(MATCH, 0, 1));
        return col;
    }

    View catchRates(Dex.Mon m) {
        LinearLayout col = a.vbox();
        col.setPadding(0, a.dp(8), 0, 0);
        float[] w = {2.4f, 1.5f, 1.5f, 2f, 2f};
        col.addView(row(w, true, "Ball", "Full HP", "1 HP", "Full HP, asleep", "1 HP, asleep"));
        if (Base.game.builtIn()) for (int i = 0; i < BALLS.length; i++) {
            // the Hub leaves out 1 HP for the Velox Ball, which only has its bonus on the first turn
            boolean oneHp = i < BALLS.length - 1;
            col.addView(row(w, false, BALLS[i],
                    chance(m, true, i, false), oneHp ? chance(m, false, i, false) : "–",
                    chance(m, true, i, true), oneHp ? chance(m, false, i, true) : "–"));
        }
        int engine = Catch.engine(Base.game.id);
        if (!Base.game.builtIn()) for (int b : Catch.balls(engine, m, dex.itemNames())) {
            boolean oneHp = b != Catch.QUICK; // like the Velox Ball: its bonus is the first turn's, at full HP
            col.addView(row(w, false, Catch.label(b),
                    odds(engine, b, m, true, false), oneHp ? odds(engine, b, m, false, false) : "–",
                    odds(engine, b, m, true, true), oneHp ? odds(engine, b, m, false, true) : "–"));
        }
        TextView note = dim(a.label("Catch rate " + m.catchRate + ". Worked out the way "
                + (Base.game.builtIn() ? "PokeMMO Hub's pokedex does." : Catch.NOTE[engine]), 13, false, 0));
        note.setPadding(a.dp(12), a.dp(10), a.dp(12), 0);
        col.addView(note);
        return col;
    }

    String chance(Dex.Mon m, boolean fullHp, int ball, boolean asleep) {
        return Dex.percent(Dex.catchChance(m.catchRate, m.hp, fullHp, BALL_RATE[ball], asleep));
    }

    String odds(int engine, int ball, Dex.Mon m, boolean fullHp, boolean asleep) {
        return Dex.percent(Catch.chance(engine, ball, m.catchRate, m.hp, fullHp, asleep));
    }

    // ---------- small pieces ----------

    LinearLayout row(float[] weights, boolean header, String... cells) {
        LinearLayout r = a.hbox();
        r.setPadding(a.dp(12), a.dp(7), a.dp(12), a.dp(7));
        for (int i = 0; i < cells.length; i++) {
            TextView t = a.label(cells[i], header ? 13 : 15, header, 0);
            if (header) t.setAlpha(0.7f);
            r.addView(t, new LinearLayout.LayoutParams(0, WRAP, weights[i]));
        }
        if (!header) r.setBackground(new RowRule(a.dp(12), a.dp(1)));
        return r;
    }

    void fillTypes(LinearLayout row, Dex.Mon m) {
        row.removeAllViews();
        for (String type : new String[]{m.type1, m.type2}) {
            if (type == null) continue;
            TextView t = a.label(type, 11, true, 0);
            t.setTextColor(WHITE);
            Integer color = TYPE_COLOR.get(type);
            t.setBackground(rounded(color != null ? color : 0xFF5A5A5A, 3));
            t.setPadding(a.dp(7), a.dp(2), a.dp(7), a.dp(2));
            LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(WRAP, WRAP);
            lp.rightMargin = a.dp(4);
            row.addView(t, lp);
        }
    }

    GradientDrawable rounded(int color, int radiusDp) { return a.rounded(color, radiusDp); }

    TextView dim(TextView t) { t.setAlpha(0.6f); return t; }

    /** A table row's background: a hairline along its top edge, and a tint when it is the row you came for. */
    static final class RowRule extends Drawable {
        final Paint paint = new Paint();
        final int inset, thickness;
        boolean tinted;

        RowRule(int inset, int thickness) { this.inset = inset; this.thickness = thickness; }

        @Override public void draw(Canvas c) {
            Rect b = getBounds();
            if (tinted) { paint.setColor((MainActivity.ACCENT & 0x00FFFFFF) | 0x33000000); c.drawRect(b, paint); } // the accent colour, faint
            paint.setColor(0x40FFFFFF);
            c.drawRect(b.left + inset, b.top, b.right - inset, b.top + thickness, paint);
        }

        @Override public void setAlpha(int alpha) { }
        @Override public void setColorFilter(android.graphics.ColorFilter f) { }
        @Override public int getOpacity() { return android.graphics.PixelFormat.TRANSLUCENT; }
    }

    /** Lets a sideways swipe anywhere on the entry step to the next or previous Pokémon, without stealing scrolls. */
    static final class SwipeFrame extends FrameLayout {
        interface Step { void by(int direction); }
        final GestureDetector detector;

        SwipeFrame(Context c, int min, Step step) {
            super(c);
            detector = new GestureDetector(c, new GestureDetector.SimpleOnGestureListener() {
                @Override public boolean onFling(MotionEvent e1, MotionEvent e2, float vx, float vy) {
                    if (e1 == null || e2 == null) return false;
                    float dx = e2.getX() - e1.getX(), dy = e2.getY() - e1.getY();
                    if (Math.abs(dx) < min || Math.abs(dx) < 2 * Math.abs(dy)) return false;
                    post(() -> step.by(dx < 0 ? 1 : -1)); // after this touch is finished: stepping rebuilds the view
                    return true;
                }
            });
        }

        @Override public boolean dispatchTouchEvent(MotionEvent ev) {
            detector.onTouchEvent(ev);
            return super.dispatchTouchEvent(ev);
        }

        // claim touches nothing else wants, or a swipe over plain text never gets past its first event
        @Override public boolean onTouchEvent(MotionEvent ev) { return true; }
    }
}
