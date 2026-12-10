package local.thor.mmochecklist;

import android.content.Intent;
import android.graphics.drawable.GradientDrawable;
import android.os.Build;
import android.os.Bundle;
import android.view.Gravity;
import android.view.InputDevice;
import android.view.KeyEvent;
import android.view.MotionEvent;
import android.view.View;
import android.view.ViewGroup;
import android.view.WindowInsets;
import android.view.WindowInsetsController;
import android.widget.AbsListView;
import android.widget.Button;
import android.widget.LinearLayout;
import android.widget.TextView;

/**
 * The app's second window: a two-pane layout on the Thor's big (top) screen, with a strip along the bottom to
 * change layout, swap screens or close. While it is open the game is either hidden behind it, or on the bottom
 * screen after a swap.
 */
public class TopActivity extends Base {
    static final int MATCH = ViewGroup.LayoutParams.MATCH_PARENT, WRAP = ViewGroup.LayoutParams.WRAP_CONTENT;

    String layout;
    boolean twoPanes;
    MapScreen map;             // Hunt, in a game with a map
    AtlasScreen atlas;         // Hunt, in a guide with an Atlas instead
    WildScreen wild;           // Area
    ChecklistScreen checklist; // Story
    DexScreen dexLeft, dexRight;
    View leftView, rightView;
    Button backBtn;            // in the strip
    Object leftScreen, rightScreen;
    int filling;               // 0: both panes show, 1: the left one fills the screen, 2: the right one does
    boolean rightActive = true, buttonsUsed; // which pane the Thor's buttons drive, once they have been used

    @Override
    protected void onCreate(Bundle state) {
        super.onCreate(state);
        top = this;
        build(layoutFrom(getIntent()));
    }

    @Override
    protected void onNewIntent(Intent intent) {
        super.onNewIntent(intent);
        build(layoutFrom(intent));
    }

    String layoutFrom(Intent i) {
        String name = i.getStringExtra("layout");
        if (name == null) name = prefs.getString("layout", MainActivity.LAYOUTS[0][0]);
        for (String[] l : layouts()) if (l[0].equals(name)) return name;
        return layouts().get(0)[0]; // the saved layout needs data this game doesn't have
    }

    @Override protected void onDestroy() { super.onDestroy(); if (top == this) top = null; }

    @Override
    public void onWindowFocusChanged(boolean has) {
        super.onWindowFocusChanged(has);
        if (has) hideBars();
    }

    /** The status and gesture bars would take about a tenth of the screen's height; swipe from an edge to see them. */
    void hideBars() {
        if (Build.VERSION.SDK_INT >= 30) {
            WindowInsetsController c = getWindow().getInsetsController();
            if (c == null) return;
            c.hide(WindowInsets.Type.systemBars());
            c.setSystemBarsBehavior(WindowInsetsController.BEHAVIOR_SHOW_TRANSIENT_BARS_BY_SWIPE);
        } else {
            getWindow().getDecorView().setSystemUiVisibility(View.SYSTEM_UI_FLAG_FULLSCREEN | View.SYSTEM_UI_FLAG_HIDE_NAVIGATION
                    | View.SYSTEM_UI_FLAG_IMMERSIVE_STICKY);
        }
    }

    // ---------- layouts ----------

    void build(String name) {
        layout = name;
        prefs.edit().putString("layout", name).apply();
        map = null;
        atlas = null;
        wild = null;
        checklist = null;
        dexLeft = dexRight = null;
        filling = 0;
        twoPanes = !name.equals("Compare");

        if (name.equals("Story")) {
            checklist = new ChecklistScreen(this, null);
            dexRight = new DexScreen(this, dex(), 2);
            leftView = checklist.root; leftScreen = checklist;
            followChecklist();
        } else if (name.equals("Area")) {
            dexRight = new DexScreen(this, dex(), 2);
            dexRight.setEntryOnly("Tap a Pokémon on the left.");
            wild = new WildScreen(this, dex());
            wild.target = (m, locKey) -> dexRight.openMon(m, locKey);
            leftView = wild.root; leftScreen = wild;
        } else if (name.equals("Browse")) {
            dexRight = new DexScreen(this, dex(), 2);
            dexRight.setEntryOnly("Tap a Pokémon on the left.");
            dexLeft = new DexScreen(this, dex(), 2);
            dexLeft.target = m -> dexRight.openMon(m, null);
            dexRight.onOpened = dexLeft::mark; // also when the entry steps to the next Pokémon
            leftView = dexLeft.root; leftScreen = dexLeft;
        } else if (name.equals("Compare")) {
            dexLeft = new DexScreen(this, dex(), 4);
            dexLeft.wide = true;
            leftView = dexLeft.root; leftScreen = dexLeft;
        } else { // Hunt
            dexRight = new DexScreen(this, dex(), 2); // before the map, which asks placePicked() as it is built
            placePicked(null);
            if (hasTab("map")) {
                map = new MapScreen(this, dex());
                leftView = map.root; leftScreen = map;
            } else {
                atlas = new AtlasScreen(this, dex());
                leftView = atlas.root; leftScreen = atlas;
            }
        }
        rightView = dexRight == null ? null : dexRight.root;
        rightScreen = dexRight;

        LinearLayout root = vbox();
        LinearLayout panes = hbox();
        panes.addView(leftView, new LinearLayout.LayoutParams(0, MATCH, 1));
        if (rightView != null) {
            rightView.setBackgroundColor(MainActivity.PANE);
            panes.addView(rightView, new LinearLayout.LayoutParams(0, MATCH, 1));
        }
        root.addView(panes, new LinearLayout.LayoutParams(MATCH, 0, 1));
        android.widget.HorizontalScrollView strip = new android.widget.HorizontalScrollView(this); // scrolls if it ever overflows
        strip.setFillViewport(true);
        strip.setBackgroundColor(MainActivity.BAR);
        strip.addView(strip());
        root.addView(strip);
        setContentView(root);
        markActive();
    }

    /** Along the bottom of every layout: the four layouts, Swap screens and Close. */
    View strip() {
        LinearLayout s = hbox();
        s.setGravity(Gravity.CENTER_VERTICAL);
        s.setPadding(dp(8), dp(6), dp(8), dp(6));
        s.setBackgroundColor(MainActivity.BAR);
        backBtn = button("‹ Back"); // where the last link came from, until a layout is picked here
        backBtn.setEnabled(!trail.isEmpty());
        backBtn.setOnClickListener(v -> backTrail());
        s.addView(backBtn);
        TextView title = label("Layout", 13, false, 0);
        title.setAlpha(0.6f);
        title.setPadding(0, 0, dp(8), 0);
        s.addView(title);
        for (String[] l : layouts()) {
            Button b = button(l[0]);
            toggle(b, l[0].equals(layout));
            b.setOnClickListener(v -> { clearTrail(); build(l[0]); });
            s.addView(b);
        }
        s.addView(new View(this), new LinearLayout.LayoutParams(0, 0, 1));
        if (twoPanes) {
            TextView tip = label("⤢ fills the screen", 13, false, 0); // short: the strip also holds Back
            tip.setAlpha(0.6f);
            tip.setPadding(0, 0, dp(8), 0);
            s.addView(tip);
        }
        Button swap = button("Swap screens"), close = button("Close");
        swap.setOnClickListener(v -> swapBelow());
        close.setOnClickListener(v -> close());
        s.addView(swap);
        s.addView(close);
        return s;
    }

    /** Story's right pane lists the Pokémon where the next unticked step is. */
    void followChecklist() {
        MainActivity.Row here = checklist.here();
        String key = here != null && here.place != null ? here.place.locKey : null;
        dexRight.setScope(here == null ? "HERE: EVERY STEP IS TICKED" : "HERE: " + here.text, key);
    }

    /** Hunt: the right pane lists the Pokémon at the place tapped on the map. */
    @Override
    boolean placePicked(Dex.Shape place) { return place == null ? showPlace(null, null) : showPlace(place.name, place.locKey); }

    /** Hunt on a guide's Atlas: the right pane lists the Pokémon of the map that is open. */
    @Override
    void atlasPicked(String title, String placeKey) {
        showPlace(title, placeKey);
    }

    @Override
    boolean listsPlaceMons() { return layout.equals("Hunt") && dexRight != null; }

    boolean showPlace(String name, String locKey) {
        if (!layout.equals("Hunt") || dexRight == null) return false;
        if (name == null && dexRight.open >= 0) return true; // Show on map clears the place: keep the entry it was asked from
        dexRight.back();
        if (name == null) {
            dexRight.setScope(hasTab("map") ? "TAP A PLACE ON THE MAP" : "PICK A MAP ON THE ATLAS", null);
            dexRight.empty.setText("Its Pokémon are listed here. Tap one to open it.");
        } else {
            dexRight.setScope(name.toUpperCase(java.util.Locale.US), locKey);
        }
        return true;
    }

    /** A pane's ⤢ button: that pane fills the screen, or goes back to sharing it. */
    @Override
    void addPaneButtons(LinearLayout bar, Object screen) {
        if (!twoPanes) return;
        Button b = button("⤢");
        b.setTextSize(26); // the glyph is small in the system font
        b.setMinWidth(0); // a square button, not the theme's wide one
        b.setMinimumWidth(0);
        b.setPadding(dp(14), 0, dp(14), 0);
        toggle(b, filling != 0); // a bar is rebuilt while its pane fills the screen (opening an entry)
        b.setOnClickListener(v -> {
            int which = screen == leftScreen ? 1 : 2;
            filling = filling == which ? 0 : which;
            toggle(b, filling != 0);
            leftView.setVisibility(filling == 2 ? View.GONE : View.VISIBLE);
            rightView.setVisibility(filling == 1 ? View.GONE : View.VISIBLE);
            if (screen instanceof DexScreen) ((DexScreen) screen).grid.setNumColumns(filling == 0 ? 2 : 4);
        });
        bar.addView(b);
    }

    // ---------- links, and changes made in the other window ----------

    @Override
    void openOnMap(Dex.Place place) {
        if (place == null || !hasTab("map")) return;
        leaving();
        if (map == null) build("Hunt"); // the layout with a map
        map.showPlace(place);
    }

    @Override
    void showMonOnMap(Dex.Mon m) {
        if (!hasTab("map")) return; // an Atlas has no places to light up
        leaving();
        if (map == null) build("Hunt");
        map.showMon(m);
    }

    /** A Pokémon's location row: its map on the Atlas (Compare has no map of its own), else Area's tables. */
    @Override
    void openArea(String area) {
        if (area == null) return;
        leaving();
        if (wild == null && areaOpensMap()) {
            if (atlas == null) build("Hunt");
            if (atlas.openArea(area, () -> areaTable(area))) return;
        }
        areaTable(area);
    }

    /** The place in Area's tables, when the Atlas has no map for it. */
    void areaTable(String area) {
        if (!hasTab("wild")) return;
        if (wild == null) build("Area");
        wild.jumpTo(area);
    }

    @Override
    boolean areaOpensMap() { return wild == null && hasTab("atlas") && !hasTab("map"); }

    @Override
    void openEntry(Dex.Mon m, String locKey) {
        leaving();
        (dexRight != null ? dexRight : dexLeft).openMon(m, locKey);
    }

    @Override
    Runnable snapshot() {
        String l = layout;
        Object[] ms = map == null ? null : map.save(), as = atlas == null ? null : atlas.save(), ws = wild == null ? null : wild.save(),
                ls = dexLeft == null ? null : dexLeft.save(), rs = dexRight == null ? null : dexRight.save();
        return () -> {
            if (!layout.equals(l)) build(l);
            if (map != null && ms != null) map.restore(ms); // before the right pane: picking a place resets it
            if (atlas != null && as != null) atlas.restore(as);
            if (wild != null && ws != null) wild.restore(ws);
            if (dexLeft != null && ls != null) dexLeft.restore(ls);
            if (dexRight != null && rs != null) dexRight.restore(rs);
        };
    }

    @Override void trailChanged() { if (backBtn != null) backBtn.setEnabled(!trail.isEmpty()); }

    @Override
    void onShared(boolean checklistChanged, boolean own) {
        if (checklistChanged && checklist != null) {
            boolean sameList = checklist.user == prefs.getLong("user", -1) && checklist.region.equals(prefs.getString("region", ""));
            if (!sameList) { build(layout); return; } // another character or region was picked below
            if (!own) checklist.reload();
            followChecklist();
        }
        // every pane, even when the change was made here: the other pane in this window has to follow
        if (map != null) map.refresh();
        if (wild != null) wild.refresh();
        if (dexLeft != null) dexLeft.refresh();
        if (dexRight != null) dexRight.refresh();
    }

    @Override void regionsChanged() {
        if (map != null) map.regionsChanged();
        if (atlas != null) atlas.regionsChanged();
    }

    // ---------- the two screens ----------

    /** Swap screens, from the strip: the bottom screen changes between the game and this app's tabs. */
    void swapBelow() {
        int small = screen(false);
        boolean tabsBelow = main != null && main.resumed && main.displayId() == small;
        bringTo(tabsBelow || main == null ? swapApp() : getPackageName(), small);
    }

    /** Closes the top screen, and puts the game back on it if it had been swapped to the bottom. */
    void close() {
        int small = screen(false), big = screen(true);
        boolean gameBelow = prefs.getBoolean("gameOnSmall", false) && main != null && main.displayId() == small;
        finish();
        if (gameBelow && bringTo(swapApp(), big)) bringTo(getPackageName(), small);
    }

    @Override
    public void onBackPressed() {
        if (backTrail()) return;
        Object active = active();
        if (active instanceof DexScreen && ((DexScreen) active).back()) return;
        close();
    }

    // ---------- the Thor's buttons and sticks (they reach this window only while it has the focus) ----------

    Object active() { return rightActive && rightScreen != null ? rightScreen : leftScreen; }

    void markActive() {
        GradientDrawable outline = rounded(0x00000000, 0);
        outline.setStroke(dp(2), MainActivity.ACCENT);
        boolean right = rightActive && rightScreen != null;
        leftView.setForeground(buttonsUsed && twoPanes && !right ? outline : null); // one pane needs no marker
        if (rightView != null) rightView.setForeground(buttonsUsed && right ? outline : null);
    }

    @Override
    public boolean dispatchKeyEvent(KeyEvent e) {
        int key = e.getKeyCode();
        boolean pad = key == KeyEvent.KEYCODE_BUTTON_L2 || key == KeyEvent.KEYCODE_BUTTON_R2 || key == KeyEvent.KEYCODE_BUTTON_L1
                || key == KeyEvent.KEYCODE_BUTTON_R1 || key == KeyEvent.KEYCODE_BUTTON_A || key == KeyEvent.KEYCODE_BUTTON_B
                || key == KeyEvent.KEYCODE_DPAD_UP || key == KeyEvent.KEYCODE_DPAD_DOWN || key == KeyEvent.KEYCODE_DPAD_LEFT
                || key == KeyEvent.KEYCODE_DPAD_RIGHT;
        if (!pad) return super.dispatchKeyEvent(e);
        if (e.getAction() != KeyEvent.ACTION_DOWN) return true;
        buttonsUsed = true;
        Object active = active();
        DexScreen d = active instanceof DexScreen ? (DexScreen) active : null;
        int stepPx = dp(70);
        switch (key) {
            case KeyEvent.KEYCODE_BUTTON_L2: rightActive = false; break;
            case KeyEvent.KEYCODE_BUTTON_R2: rightActive = true; break;
            case KeyEvent.KEYCODE_BUTTON_B: onBackPressed(); return true;
            case KeyEvent.KEYCODE_BUTTON_A: if (d != null && d.openMon != null) { showMonOnMap(d.openMon); return true; } break;
            case KeyEvent.KEYCODE_BUTTON_L1: case KeyEvent.KEYCODE_BUTTON_R1: {
                boolean forward = key == KeyEvent.KEYCODE_BUTTON_R1;
                if (active == map && map != null) map.map.zoomBy(forward ? 1.3f : 1 / 1.3f, map.map.getWidth() / 2f, map.map.getHeight() / 2f);
                else if (d != null && d.open >= 0) d.stepBy(forward ? 1 : -1);
                else scroll(active, forward ? dp(300) : -dp(300));
                break;
            }
            case KeyEvent.KEYCODE_DPAD_UP: case KeyEvent.KEYCODE_DPAD_DOWN: {
                int dy = key == KeyEvent.KEYCODE_DPAD_DOWN ? stepPx : -stepPx;
                if (active == map && map != null) map.map.panBy(0, -dy); else scroll(active, dy);
                break;
            }
            default: { // left, right
                int dx = key == KeyEvent.KEYCODE_DPAD_RIGHT ? stepPx : -stepPx;
                if (active == map && map != null) map.map.panBy(-dx, 0);
                else if (d != null && d.open >= 0) d.stepBy(dx > 0 ? 1 : -1);
            }
        }
        markActive();
        return true;
    }

    /** Scrolls the list a pane is showing. */
    void scroll(Object screen, int dy) {
        AbsListView list = null;
        if (screen instanceof ChecklistScreen) list = ((ChecklistScreen) screen).list;
        else if (screen instanceof WildScreen) list = ((WildScreen) screen).list;
        else if (screen instanceof DexScreen) {
            DexScreen d = (DexScreen) screen;
            if (d.open >= 0 && d.guide != null) { d.guide.scroll.smoothScrollBy(0, dy); return; } // a guide's entry scrolls as a page
            list = d.open >= 0 ? d.entryList : d.scopeKey != null ? d.placeList : d.grid;
        }
        if (list != null) list.scrollListBy(dy);
    }

    @Override
    public boolean onGenericMotionEvent(MotionEvent e) {
        boolean stick = (e.getSource() & InputDevice.SOURCE_JOYSTICK) == InputDevice.SOURCE_JOYSTICK && e.getAction() == MotionEvent.ACTION_MOVE;
        if (!stick || map == null || active() != map) return super.onGenericMotionEvent(e);
        float x = e.getAxisValue(MotionEvent.AXIS_X), y = e.getAxisValue(MotionEvent.AXIS_Y);
        if (Math.abs(x) < 0.2f && Math.abs(y) < 0.2f) return true; // the stick's resting wobble
        map.map.panBy(-x * dp(14), -y * dp(14));
        return true;
    }
}
