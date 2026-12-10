package local.thor.mmochecklist;

import android.app.ActivityOptions;
import android.app.AlertDialog;
import android.content.ContentValues;
import android.content.Intent;
import android.content.SharedPreferences;
import android.content.res.ColorStateList;
import android.database.Cursor;
import android.database.sqlite.SQLiteDatabase;
import android.graphics.Paint;
import android.graphics.Typeface;
import android.graphics.drawable.ColorDrawable;
import android.graphics.drawable.GradientDrawable;
import android.graphics.drawable.LayerDrawable;
import android.hardware.display.DisplayManager;
import android.os.Bundle;
import android.text.InputType;
import android.view.Display;
import android.view.Gravity;
import android.view.View;
import android.view.ViewGroup;
import android.view.inputmethod.EditorInfo;
import android.widget.BaseAdapter;
import android.widget.Button;
import android.widget.CheckBox;
import android.widget.EditText;
import android.widget.FrameLayout;
import android.widget.LinearLayout;
import android.widget.ListView;
import android.widget.RadioButton;
import android.widget.RadioGroup;
import android.widget.ScrollView;
import android.widget.TextView;
import android.widget.Toast;

import java.io.File;
import java.io.FileOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.util.ArrayList;
import java.util.HashSet;
import java.util.List;
import java.util.Set;

/**
 * The app's tabbed window: Checklist, Map, Pokédex and Filters behind a rail on the left. It normally sits on the
 * Thor's bottom screen. Steps come from the bundled PokeMMODb.db (BirdKeeperSneg's tracker data, built from
 * MightyBoxer's storyline guide); characters and ticked steps live in this app's own progress.db.
 */
public class MainActivity extends Base {
    /** PokeMMO's catch ticks made with no character (kept as "pokemmo:-1") move to the first one added; ? is its key. */
    public static final String[] ADOPT_TICKS = {"UPDATE OR IGNORE caught SET save = ? WHERE save = 'pokemmo:-1'",
            "DELETE FROM caught WHERE save = 'pokemmo:-1'"};
    static final String[] REGIONS = {"Kanto", "Johto", "Hoenn", "Sinnoh", "Unova"};
    static final int ACCENT = 0xFFB39DDB, BAR = 0xFF1E1E2A, PANE = 0xFF26262E, TEAL = 0xFF80CBC4,
            PICKED = 0xFF4A4560; // fill of the picked one in a list: the open layout, the tile whose entry is showing
    static final int TAB_CHECKLIST = 0, TAB_DEX = 1, TAB_MAP = 2, TAB_FILTERS = 3, TAB_OPTIONS = 4, TAB_WILD = 5, TAB_ITEMS = 6, TAB_INFO = 7, TAB_ATLAS = 8;
    /** Each tab's key in a game's tab list (Game.tabs), by tab number. */
    static final String[] TAB_KEYS = {"checklist", "dex", "map", "filters", "options", "wild", "items", "info", "atlas"};
    /** The top-screen layouts: name, then what its two panes are. */
    static final String[][] LAYOUTS = {
            {"Hunt", "Map + the Pokémon at a place"},
            {"Story", "Checklist + the Pokémon where your next step is"},
            {"Area", "Wild Encounters + Pokémon entry"},
            {"Browse", "Pokédex list + Pokémon entry"},
            {"Compare", "Locations + catch odds for one Pokémon"}};

    LinearLayout rail;
    FrameLayout content;
    View checklistView; // the start screen or the checklist, whichever the Checklist tab is showing
    ChecklistScreen checklist; // null while the start screen is showing
    // the three lookup screens are built the first time their tab is opened
    DexScreen dexScreen;
    MapScreen mapScreen;
    FiltersScreen filtersScreen;
    OptionsScreen optionsScreen;
    WildScreen wildScreen;
    ItemsScreen itemsScreen;
    InfoScreen infoScreen;
    AtlasScreen atlasScreen;
    int tab;
    boolean resumed;
    Updater updater;

    public static final class Row {
        final boolean header;
        final int stepId;
        final String text;
        Dex.Place place; // for a heading: where the map can jump to, or null
        public Row(boolean header, int stepId, String text) { this.header = header; this.stepId = stepId; this.text = text; }
    }

    @Override
    protected void onCreate(Bundle state) {
        super.onCreate(state);
        main = this;

        LinearLayout shell = hbox();
        rail = vbox();
        ScrollView railScroll = new ScrollView(this); // more items than fit scroll, rather than squeezing
        railScroll.setBackgroundColor(BAR);
        railScroll.setFillViewport(true); // a short rail keeps Options, Screens and Minimize at the bottom
        railScroll.setVerticalScrollbarPosition(View.SCROLLBAR_POSITION_LEFT); // along the screen's edge
        railScroll.setScrollbarFadingEnabled(false); // always there while the rail runs past the screen
        railScroll.addView(rail);
        shell.addView(railScroll, new LinearLayout.LayoutParams(dp(73), ViewGroup.LayoutParams.MATCH_PARENT));
        content = new FrameLayout(this);
        shell.addView(content, new LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.MATCH_PARENT, 1));
        setContentView(shell);

        if (userName(prefs.getLong("user", -1)) != null) showChecklist(); else showStart();
        selectTab(prefs.getInt("tab", TAB_CHECKLIST));

        updater = new Updater(this);
        updater.takeTestFeed(getIntent());
        AddGuides.takeTestFeed(getIntent());
        // one offer at a time: what's new after an update, the usage stats question, then a new app version, then guide updates
        boolean firstRun = !prefs.contains("whatsNewSeen");
        Runnable checks = () -> updater.check(false, () -> AddGuides.checkUpdates(this));
        boolean updated = !firstRun || prefs.getBoolean("guidesOffered", false); // an earlier version ran here
        Runnable offers = () -> Regions.offerAfterUpdate(this, updated, checks); // the checks wait until the offer closes
        if (state == null) WhatsNew.onLaunch(this, () -> Stats.askOnce(this, firstRun, offers)); else checks.run();
        if (state == null) Stats.send(this);
        if (state == null) AddGuides.offerOnce(this);
        if (AddGuides.testInstall != null) new AddGuides(this, false);
    }

    @Override
    protected void onNewIntent(android.content.Intent i) {
        super.onNewIntent(i);
        if (updater != null) updater.takeTestFeed(i);
        AddGuides.takeTestFeed(i);
        if (AddGuides.testInstall != null) new AddGuides(this, false);
    }

    @Override protected void onResume() { super.onResume(); resumed = true; if (updater != null) updater.resume(); }

    @Override protected void onPause() { super.onPause(); resumed = false; }

    @Override protected void onDestroy() { super.onDestroy(); if (main == this) main = null; }

    // ---------- tab rail ----------

    void selectTab(int which) {
        dex();
        if (which != TAB_OPTIONS && (which >= TAB_KEYS.length || !hasTab(TAB_KEYS[which]))) which = TAB_DEX; // a tab this game doesn't have
        tab = which;
        prefs.edit().putInt("tab", tab).apply();
        if (tab == TAB_DEX && dexScreen == null) content.addView((dexScreen = new DexScreen(this, dex, 2)).root);
        if (tab == TAB_MAP && mapScreen == null) content.addView((mapScreen = new MapScreen(this, dex)).root);
        if (tab == TAB_FILTERS && filtersScreen == null) content.addView((filtersScreen = new FiltersScreen(this)).root);
        if (tab == TAB_OPTIONS && optionsScreen == null) content.addView((optionsScreen = new OptionsScreen(this)).root);
        if (tab == TAB_WILD && wildScreen == null) content.addView((wildScreen = new WildScreen(this, dex)).root);
        if (tab == TAB_ITEMS && itemsScreen == null) content.addView((itemsScreen = new ItemsScreen(this, dex)).root);
        if (tab == TAB_INFO && infoScreen == null) content.addView((infoScreen = new InfoScreen(this, dex)).root);
        if (tab == TAB_ATLAS && atlasScreen == null) content.addView((atlasScreen = new AtlasScreen(this, dex)).root);
        refreshTab(); // pick up filter changes made on another tab
        // tabs are hidden and shown, never removed: a list put back on screen ignores taps until its next layout
        checklistView.setVisibility(tab == TAB_CHECKLIST ? View.VISIBLE : View.GONE);
        if (dexScreen != null) dexScreen.root.setVisibility(tab == TAB_DEX ? View.VISIBLE : View.GONE);
        if (mapScreen != null) mapScreen.root.setVisibility(tab == TAB_MAP ? View.VISIBLE : View.GONE);
        if (filtersScreen != null) filtersScreen.root.setVisibility(tab == TAB_FILTERS ? View.VISIBLE : View.GONE);
        if (optionsScreen != null) optionsScreen.root.setVisibility(tab == TAB_OPTIONS ? View.VISIBLE : View.GONE);
        if (wildScreen != null) wildScreen.root.setVisibility(tab == TAB_WILD ? View.VISIBLE : View.GONE);
        if (itemsScreen != null) itemsScreen.root.setVisibility(tab == TAB_ITEMS ? View.VISIBLE : View.GONE);
        if (infoScreen != null) infoScreen.root.setVisibility(tab == TAB_INFO ? View.VISIBLE : View.GONE);
        if (atlasScreen != null) atlasScreen.root.setVisibility(tab == TAB_ATLAS ? View.VISIBLE : View.GONE);
        drawRail();
    }

    @Override void regionsChanged() {
        if (mapScreen != null) mapScreen.regionsChanged();
        if (atlasScreen != null) atlasScreen.regionsChanged();
        if (optionsScreen != null) optionsScreen.refresh();
    }

    void refreshTab() {
        if (tab == TAB_DEX && dexScreen != null) dexScreen.refresh();
        if (tab == TAB_MAP && mapScreen != null) mapScreen.refresh();
        if (tab == TAB_FILTERS && filtersScreen != null) filtersScreen.refresh();
        if (tab == TAB_OPTIONS && optionsScreen != null) optionsScreen.refresh();
        if (tab == TAB_WILD && wildScreen != null) wildScreen.refresh();
        if (tab == TAB_ATLAS && atlasScreen != null && Base.game.builtIn()) atlasScreen.renderPanel(); // PokeMMO's lists follow the filters
    }

    @Override
    void onShared(boolean checklistChanged, boolean own) {
        drawRail();
        if (own) return; // this window's screens already redrew themselves
        refreshTab();
        if (checklistChanged && checklist != null) checklist.reload();
    }

    // ---------- links between the tabs ----------

    @Override
    Runnable snapshot() {
        int t = tab;
        Object[] s = t == TAB_DEX && dexScreen != null ? dexScreen.save() : t == TAB_MAP && mapScreen != null ? mapScreen.save()
                : t == TAB_WILD && wildScreen != null ? wildScreen.save() : t == TAB_ATLAS && atlasScreen != null ? atlasScreen.save() : null;
        return () -> {
            selectTab(t);
            if (s == null) return;
            if (t == TAB_DEX) dexScreen.restore(s);
            else if (t == TAB_MAP) mapScreen.restore(s);
            else if (t == TAB_WILD) wildScreen.restore(s);
            else atlasScreen.restore(s);
        };
    }

    @Override void trailChanged() { drawRail(); }

    @Override
    void openOnMap(Dex.Place place) {
        if (place == null) return;
        leaving();
        selectTab(TAB_MAP);
        mapScreen.showPlace(place);
    }

    @Override
    void showMonOnMap(Dex.Mon m) {
        leaving();
        selectTab(TAB_MAP);
        mapScreen.showMon(m);
    }

    @Override
    void openArea(String area) {
        if (!hasTab("wild") || area == null) return;
        leaving();
        selectTab(TAB_WILD);
        wildScreen.jumpTo(area);
    }

    @Override
    void openEntry(Dex.Mon m, String locKey) {
        leaving();
        selectTab(TAB_DEX);
        dexScreen.openMon(m, locKey);
    }

    void drawRail() {
        rail.removeAllViews();
        int on = filters.activeCount();
        if (!trail.isEmpty()) railItem("‹ Back", false, v -> backTrail()); // where the last link came from
        for (String key : game.tabs) {
            if (!hasTab(key)) continue;
            int t = java.util.Arrays.asList(TAB_KEYS).indexOf(key);
            String label = key.equals("checklist") ? "Checklist" : key.equals("map") ? "Map" : key.equals("dex") ? "Pokédex"
                    : key.equals("wild") ? "Wild Encounters" : key.equals("items") ? "Items" : key.equals("info") ? "Info" : key.equals("atlas") ? "Atlas"
                    : on == 0 ? "Filters" : "Filters (" + on + ")";
            if (t >= 0) railItem(label, tab == t, v -> { clearTrail(); selectTab(t); });
        }
        rail.addView(new View(this), new LinearLayout.LayoutParams(0, 0, 1)); // nothing, once the rail scrolls
        railItem("Options", tab == TAB_OPTIONS, v -> { clearTrail(); selectTab(TAB_OPTIONS); });
        railItem("Screens", false, v -> showScreensSheet());
        railItem("Minimize", false, v -> moveTaskToBack(true)); // behind whatever was open on this screen; ticks are already saved
    }

    void railItem(String text, boolean active, View.OnClickListener action) {
        TextView t = label(text, 13, active, 0);
        t.setGravity(Gravity.CENTER);
        t.setDefaultFocusHighlightEnabled(false); // the grey focus tint hid which tab is picked
        if (active) {
            t.setTextColor(ACCENT);
            LayerDrawable bg = new LayerDrawable(new ColorDrawable[]{new ColorDrawable(ACCENT), new ColorDrawable(0xFF2C2C3E)});
            bg.setLayerInset(1, dp(3), 0, 0, 0);
            t.setBackground(bg);
        }
        t.setOnClickListener(action);
        rail.addView(t, new LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, dp(59)));
    }

    void showInChecklistTab(View v) {
        if (checklistView != null) content.removeView(checklistView);
        checklistView = v;
        content.addView(v, 0);
        v.setVisibility(tab == TAB_CHECKLIST ? View.VISIBLE : View.GONE);
    }

    @Override
    public void onBackPressed() {
        if (backTrail()) return;
        if (tab == TAB_DEX && dexScreen.back()) return;
        super.onBackPressed();
    }

    String userName(long id) {
        try (Cursor c = save.rawQuery("SELECT name FROM users WHERE id=?", new String[]{String.valueOf(id)})) {
            return c.moveToFirst() ? c.getString(0) : null;
        }
    }

    int stepCount(String region) {
        try (Cursor c = guide.rawQuery("SELECT COUNT(*) FROM " + region + "ProgressClass", null)) {
            c.moveToFirst();
            return c.getInt(0);
        }
    }

    /** "Go north.Talk to Elm." -> bullet lines; only splits where a lowercase word ends, so "S.S. ANNE" and "mr.mime" stay whole. */
    public static String tidy(String s) {
        String t = s.trim().replaceAll("(?<=[a-z0-9)])\\.(?=[A-Z])", "\n• ");
        if (t.endsWith(".")) t = t.substring(0, t.length() - 1);
        return "• " + t;
    }

    // ---------- Start screen: character + region ----------

    void showStart() {
        ScrollView scroll = new ScrollView(this);
        LinearLayout col = vbox();
        col.setPadding(dp(24), dp(16), dp(24), dp(24));
        scroll.addView(col);

        col.addView(label("ThorDex", 26, true, 0));

        col.addView(label("Character", 18, true, 16));
        RadioGroup users = new RadioGroup(this);
        users.setId(View.generateViewId());
        long current = prefs.getLong("user", -1);
        try (Cursor c = save.rawQuery("SELECT id, name FROM users ORDER BY name", null)) {
            while (c.moveToNext()) {
                RadioButton r = radio(c.getString(1));
                r.setTag(c.getLong(0));
                users.addView(r);
                if (c.getLong(0) == current) users.check(r.getId());
            }
        }
        if (users.getChildCount() == 0) col.addView(label("No characters yet. Add one below.", 16, false, 4));
        col.addView(users);

        LinearLayout addRow = hbox();
        EditText name = new EditText(this);
        name.setHint("New character name");
        name.setSingleLine();
        name.setInputType(InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_FLAG_CAP_WORDS);
        // landscape keyboards otherwise go full-screen and hide the app
        name.setImeOptions(EditorInfo.IME_FLAG_NO_EXTRACT_UI | EditorInfo.IME_ACTION_DONE);
        addRow.addView(name, new LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1));
        Button add = button("Add");
        name.setOnEditorActionListener((v, actionId, e) -> add.performClick());
        add.setOnClickListener(v -> {
            String n = name.getText().toString().trim();
            if (n.isEmpty()) return;
            ContentValues cv = new ContentValues();
            cv.put("name", n);
            long id = save.insertWithOnConflict("users", null, cv, SQLiteDatabase.CONFLICT_IGNORE);
            if (id == -1) { toast("There's already a character called " + n); return; }
            if (prefs.getLong("user", -1) == -1) // ticks made before there was a character become this one's
                for (String q : ADOPT_TICKS) save.execSQL(q, q.contains("?") ? new Object[]{"pokemmo:" + id} : new Object[0]);
            prefs.edit().putLong("user", id).apply();
            showStart();
        });
        addRow.addView(add);
        col.addView(addRow);

        col.addView(label("Region", 18, true, 16));
        RadioGroup regions = new RadioGroup(this);
        regions.setId(View.generateViewId());
        String curRegion = prefs.getString("region", REGIONS[0]);
        for (String r : REGIONS) {
            RadioButton rb = radio(r + "   (" + stepCount(r) + " steps)");
            rb.setTag(r);
            regions.addView(rb);
            if (r.equals(curRegion)) regions.check(rb.getId());
        }
        if (regions.getCheckedRadioButtonId() == View.NO_ID) regions.check(regions.getChildAt(0).getId());
        col.addView(regions);

        Button open = button("Open checklist");
        open.setTextSize(20);
        open.setOnClickListener(v -> {
            int uid = users.getCheckedRadioButtonId();
            if (uid == View.NO_ID) { toast("Pick or add a character first"); return; }
            RadioButton u = users.findViewById(uid);
            RadioButton r = regions.findViewById(regions.getCheckedRadioButtonId());
            prefs.edit().putLong("user", (Long) u.getTag()).putString("region", (String) r.getTag()).apply();
            showChecklist();
        });
        LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT);
        lp.topMargin = dp(16);
        col.addView(open, lp);

        TextView credit = label("Steps from MightyBoxer's PokeMMO storyline guide, via BirdKeeperSneg's Story Progress Tracker. "
                + "Pokédex data, items and sprites from PokeMMO Hub; region maps from Team Synergy. Used with their permission. Atlas maps read from FireRed, Emerald, HeartGold, Platinum and Black, which PokeMMO runs on.\n"
                + "Not affiliated with PokeMMO, Nintendo, Game Freak or The Pokémon Company. Pokémon names and art belong to them.", 13, false, 16);
        credit.setAlpha(0.6f);
        col.addView(credit);
        LinearLayout version = hbox();
        version.setGravity(android.view.Gravity.CENTER_VERTICAL);
        TextView v = label("Version " + Updater.installedName(this), 13, false, 0);
        v.setAlpha(0.6f);
        version.addView(v, new LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1));
        Button check = button("Check for updates");
        check.setOnClickListener(x -> updater.check(true));
        version.addView(check);
        col.addView(version);

        checklist = null;
        showInChecklistTab(scroll);
    }

    // ---------- Checklist screen ----------

    void showChecklist() {
        checklist = new ChecklistScreen(this, this::showStart);
        showInChecklistTab(checklist.root);
        if (top != null) top.onShared(true, false); // a new character or region: the top window's checklist follows
    }

    /** Index to scroll to: the location heading above the first unticked step. */
    public static int firstOpen(List<Row> rows, Set<Integer> done) {
        for (int i = 0; i < rows.size(); i++) {
            Row r = rows.get(i);
            if (!r.header && !done.contains(r.stepId)) return (i > 0 && rows.get(i - 1).header) ? i - 1 : i;
        }
        return Math.max(0, rows.size() - 1);
    }

    // ---------- small view helpers ----------

    RadioButton radio(String s) {
        RadioButton r = new RadioButton(this);
        r.setId(View.generateViewId());
        r.setText(s);
        r.setTextSize(18);
        return r;
    }

    // ---------- the two screens ----------

    /** Trades places with PokeMMO: this window goes to the other screen and the game comes to this one. */
    void swapScreens() {
        int here = displayId(), other = here == screen(true) ? screen(false) : screen(true);
        if (other < 0) { toast("No second screen found"); return; }
        if (bringTo(getPackageName(), other)) bringTo(swapApp(), here);
    }

    /** Opens one of the two-pane layouts on the big screen. */
    void openLayout(String name) {
        int big = screen(true);
        if (big < 0) { toast("No second screen found"); return; }
        prefs.edit().putString("layout", name).apply();
        boolean first = top == null; // changing layout from the sheet leaves the bottom screen as it is
        Intent i = new Intent(this, TopActivity.class).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK).putExtra("layout", name);
        startActivity(i, ActivityOptions.makeBasic().setLaunchDisplayId(big).toBundle());
        // the layout takes the top screen, so the game comes down here and stays playable; Swap screens shows the tabs.
        // shortcut: this starts the game if it isn't running (an app can't tell), so a layout always brings the game up
        if (first) bringTo(swapApp(), screen(false));
    }

    /** The rail's Screens item: pick a top-screen layout, swap screens, or close the top screen. */
    void showScreensSheet() {
        LinearLayout sheet = vbox();
        sheet.setPadding(dp(12), dp(12), dp(12), dp(12));
        AlertDialog dialog = new AlertDialog.Builder(this).setView(sheet).create();
        TextView title = label("TOP-SCREEN LAYOUT", 15, true, 0);
        title.setTextColor(ACCENT);
        sheet.addView(title);
        String current = top == null ? null : top.layout;
        for (String[] l : layouts()) {
            boolean on = l[0].equals(current);
            LinearLayout row = hbox();
            row.setGravity(Gravity.CENTER_VERTICAL);
            row.setPadding(dp(10), dp(8), dp(10), dp(8));
            GradientDrawable bg = rounded(on ? PICKED : DexScreen.TILE, 4);
            if (on) bg.setStroke(dp(2), ACCENT);
            row.setBackground(bg);
            TextView name = label(l[0], 16, true, 0);
            name.setTextColor(DexScreen.WHITE);
            row.addView(name, new LinearLayout.LayoutParams(dp(86), ViewGroup.LayoutParams.WRAP_CONTENT)); // "Compare" clear of its description
            TextView what = label(l[1], 13, false, 0);
            what.setAlpha(0.6f);
            row.addView(what, new LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1));
            if (on) { TextView now = label("on now", 13, true, 0); now.setTextColor(ACCENT); row.addView(now); }
            row.setOnClickListener(v -> { dialog.dismiss(); openLayout(l[0]); });
            LinearLayout.LayoutParams at = new LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT);
            at.topMargin = dp(6);
            sheet.addView(row, at);
        }
        TextView hint = label("The game takes whichever screen this app is not using. With a layout on top, the game is here on the bottom until you swap.", 13, false, 8);
        hint.setAlpha(0.6f);
        sheet.addView(hint);
        LinearLayout actions = hbox();
        Button swap = button("Swap screens"), close = button("Close top screen"), done = button("Done");
        toggle(swap, true);
        done.setOnClickListener(v -> dialog.dismiss());
        swap.setOnClickListener(v -> { dialog.dismiss(); if (top != null) top.swapBelow(); else swapScreens(); });
        close.setEnabled(top != null);
        close.setOnClickListener(v -> { dialog.dismiss(); if (top != null) top.close(); });
        actions.addView(swap);
        actions.addView(close);
        actions.addView(new View(this), new LinearLayout.LayoutParams(0, 0, 1));
        actions.addView(done);
        sheet.addView(actions);
        dialog.getWindow().setBackgroundDrawable(rounded(PANE, 8)); // the app's pane colour, not the theme's grey
        dialog.show();
    }
}
