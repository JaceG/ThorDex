package local.thor.mmochecklist;

import android.app.Activity;
import android.app.ActivityOptions;
import android.content.Intent;
import android.content.SharedPreferences;
import android.content.res.ColorStateList;
import android.database.sqlite.SQLiteDatabase;
import android.graphics.Paint;
import android.graphics.Typeface;
import android.graphics.drawable.GradientDrawable;
import android.hardware.display.DisplayManager;
import android.os.Bundle;
import android.view.Display;
import android.widget.Button;
import android.widget.LinearLayout;
import android.widget.TextView;
import android.widget.Toast;

import java.io.File;
import java.io.FileInputStream;
import java.io.FileOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.util.ArrayList;
import java.util.List;

/**
 * What the app's two windows have in common. MainActivity is the tabbed window (normally on the bottom screen);
 * TopActivity shows a two-pane layout on the big screen. They run in one process and share the filters, the
 * databases and the checklist through the static fields here.
 */
abstract class Base extends Activity {
    static final String GAME = "eu.pokemmo.client";

    /**
     * Every search box: no autocorrect and no capitals, so a place or Pokémon name ("Eterna", "Farfetch'd") arrives as
     * typed. NO_SUGGESTIONS alone didn't stop Gboard on the Thor turning "Eterna" into "Eternal" (2026-12-09).
     */
    static final int SEARCH_INPUT = android.text.InputType.TYPE_CLASS_TEXT | android.text.InputType.TYPE_TEXT_VARIATION_FILTER
            | android.text.InputType.TYPE_TEXT_FLAG_NO_SUGGESTIONS;
    /** A character's name: capitals kept, no autocorrect (as a person's name, Gboard still corrected it). */
    static final int NAME_INPUT = SEARCH_INPUT | android.text.InputType.TYPE_TEXT_FLAG_CAP_WORDS;

    static SharedPreferences prefs;
    static SQLiteDatabase guide, save;
    static Dex dex;
    static Game game; // the guide that is open: its data, filters and swap app
    static Filters filters = new Filters(); // replaced by the open game's own filters
    static MainActivity main; // the window that is alive right now, or null
    static TopActivity top;
    static int shown; // windows that are visible; the updater installs a quiet update when this falls to 0

    @Override protected void onStart() { super.onStart(); shown++; }

    @Override protected void onStop() {
        super.onStop();
        if (--shown == 0 && main != null && main.updater != null) main.updater.whenAway();
    }

    @Override
    protected void onCreate(Bundle state) {
        super.onCreate(state);
        if (prefs != null) return; // the other window already set things up
        prefs = getApplicationContext().getSharedPreferences("state", MODE_PRIVATE);
        // the checklist: bump its version when PokeMMODb.db's text changes, so installs copy it again (ticks are in progress.db)
        guide = SQLiteDatabase.openDatabase(copyDb("PokeMMODb.db", "guide.db", "2").getPath(), null, SQLiteDatabase.OPEN_READONLY);
        save = getApplicationContext().openOrCreateDatabase("progress.db", MODE_PRIVATE, null);
        save.execSQL("CREATE TABLE IF NOT EXISTS users(id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT UNIQUE NOT NULL)");
        save.execSQL("CREATE TABLE IF NOT EXISTS done(user INTEGER, region TEXT, step INTEGER, PRIMARY KEY(user, region, step))");
        save.execSQL("CREATE TABLE IF NOT EXISTS caught(save TEXT, mon INTEGER, PRIMARY KEY(save, mon))");
        game = Game.find(Game.installed(getFilesDir()), prefs.getString("game", Game.BUILT_IN));
        loadFilters();
        Stats.watchCrashes(getFilesDir());
        Stats.opened(game.id);
    }

    /** Keep the controller on the game: Option "Keep controls on the game", on unless turned off. */
    static boolean keepPad() { return prefs.getBoolean("keepPad", true); }

    /**
     * Keep the controller on the game: ThorDex's windows refuse key focus, so a tap on them leaves it on the game. But a
     * window that Android has just focused (a launch, a search box) must keep taking keys until it loses focus to the
     * game, or Android keeps its screen "focused" with nothing to send keys to, and a controller button then raises
     * "ThorDex isn't responding" (seen on the Thor, 2026-12-09). So: focusable while ThorDex is the top resumed app (on
     * the focused screen: a launch, a search box), and not focusable from the moment another screen's app is. Window
     * focus can't tell: Android keeps each screen's window focused, whichever screen has the controller (measured).
     */
    @Override protected void onResume() {
        super.onResume();
        setTakesPad(true);
        if (keepPad()) getWindow().getDecorView().postDelayed(() -> { if (!topResumed && keepPad() && !isDestroyed()) setTakesPad(false); }, 1000);
        Saves.watch();
    }

    boolean topResumed, wantKeyboard; // on the screen that has the controller, as Android last said

    @Override public void onTopResumedActivityChanged(boolean top) {
        super.onTopResumedActivityChanged(top);
        topResumed = top;
        if (keepPad()) setTakesPad(top); // the game (or anything else) has the keys now: taps here won't take them
    }

    /** After a search box tap brought ThorDex to the front: the keyboard can only open once the window has focus. */
    @Override public void onWindowFocusChanged(boolean has) {
        super.onWindowFocusChanged(has);
        if (has && wantKeyboard) getWindow().getDecorView().post(() -> {
            wantKeyboard = false;
            if (getCurrentFocus() instanceof android.widget.EditText)
                ((android.view.inputmethod.InputMethodManager) getSystemService(INPUT_METHOD_SERVICE)).showSoftInput(getCurrentFocus(), 0);
        });
    }

    /** While ThorDex holds key focus with the controller kept for the game, its buttons and D-pad do nothing here. */
    @Override public boolean dispatchKeyEvent(android.view.KeyEvent e) {
        int k = e.getKeyCode();
        boolean pad = android.view.KeyEvent.isGamepadButton(k) || (k >= android.view.KeyEvent.KEYCODE_DPAD_UP && k <= android.view.KeyEvent.KEYCODE_DPAD_CENTER);
        if (pad && keepPad() && !(getCurrentFocus() instanceof android.widget.EditText)) return true;
        return super.dispatchKeyEvent(e);
    }

    @Override
    protected void onActivityResult(int request, int result, android.content.Intent data) {
        super.onActivityResult(request, result, data);
        if (request == Saves.PICK && result == RESULT_OK && data != null && data.getData() != null) Saves.picked(this, data.getData());
    }

    /**
     * A tap on a window that can't take key focus leaves Android's focused screen (and so the Thor's controller) on
     * the game (measured on the Thor, 2026-12-09). Only a search box needs the keyboard, so a tap on one hands focus
     * to ThorDex until the next tap elsewhere. Android then keeps ThorDex's screen in front with nothing to send keys
     * to, so the controller comes back after one tap on the game; an app can't give it back itself.
     */
    @Override
    public boolean dispatchTouchEvent(android.view.MotionEvent e) {
        // a dialog that refuses key focus isn't modal: a tap outside it closes it (ACTION_OUTSIDE, in the dialog) and
        // must not also press what's underneath
        // (the dialog gets the tap first, as ACTION_OUTSIDE, and is already closed when it reaches this window)
        if (e.getActionMasked() == android.view.MotionEvent.ACTION_DOWN)
            swallowing = openDialog() || Math.abs(outsideDown - e.getDownTime()) < 100;
        if (swallowing) return true;
        if (e.getActionMasked() == android.view.MotionEvent.ACTION_DOWN && keepPad()) {
            boolean text = textAt(getWindow().getDecorView(), (int) e.getRawX(), (int) e.getRawY());
            if (!text) {
                wantKeyboard = false;
                ((android.view.inputmethod.InputMethodManager) getSystemService(INPUT_METHOD_SERVICE))
                        .hideSoftInputFromWindow(getWindow().getDecorView().getWindowToken(), 0);
                if (getCurrentFocus() instanceof android.widget.EditText) { // or Android shows the keyboard again on its own
                    android.view.View root = getWindow().getDecorView();
                    root.setFocusableInTouchMode(true);
                    root.requestFocus();
                }
            }
            if (text) setTakesPad(true); // giving it up waits for the focus to go: see onResume
            // a tap on a window that couldn't take focus doesn't move Android's focused screen: bring ThorDex to the
            // front so this one tap opens the keyboard (onWindowFocusChanged shows it)
            if (text && !topResumed) {
                wantKeyboard = true;
                startActivity(new android.content.Intent(this, getClass()).addFlags(android.content.Intent.FLAG_ACTIVITY_REORDER_TO_FRONT | android.content.Intent.FLAG_ACTIVITY_SINGLE_TOP));
            }
        }
        return super.dispatchTouchEvent(e);
    }

    void setTakesPad(boolean takes) {
        int f = android.view.WindowManager.LayoutParams.FLAG_NOT_FOCUSABLE;
        getWindow().setFlags(takes ? 0 : f, f);
        takesPad = takes;
        // a window rebuilt (a guide switched) leaves its dialogs "showing" but gone: changing one then crashes (seen on the Thor)
        for (android.app.Dialog d : dialogs) if (d.isShowing() && d.getWindow().getDecorView().isAttachedToWindow()) padFlags(d);
    }

    boolean takesPad = true, swallowing;
    long outsideDown; // the down time of the last tap outside a dialog, which the dialog saw first
    final List<android.app.Dialog> dialogs = new ArrayList<>(); // this window's dialogs: they follow Keep controls too

    /** A dialog takes key focus only when this window would (or it has a text box), so tapping it leaves the controller
     *  on the game; it still closes on a tap outside it. */
    void padFlags(android.app.Dialog d) {
        android.view.Window w = d.getWindow();
        int f = android.view.WindowManager.LayoutParams.FLAG_NOT_FOCUSABLE;
        w.setFlags(takesPad || textIn(w.peekDecorView()) ? 0 : f, f);
        w.addFlags(android.view.WindowManager.LayoutParams.FLAG_WATCH_OUTSIDE_TOUCH);
    }

    /** A window closed or rebuilt (a guide opened after a download) closes its dialogs first, or Android logs them as leaked. */
    @Override protected void onDestroy() {
        for (android.app.Dialog d : new ArrayList<>(dialogs)) if (d.isShowing()) d.dismiss();
        super.onDestroy();
    }

    boolean openDialog() {
        dialogs.removeIf(d -> !d.isShowing());
        return !dialogs.isEmpty();
    }

    static boolean textIn(android.view.View v) {
        if (v instanceof android.widget.EditText) return true;
        if (v instanceof android.view.ViewGroup)
            for (int i = 0; i < ((android.view.ViewGroup) v).getChildCount(); i++) if (textIn(((android.view.ViewGroup) v).getChildAt(i))) return true;
        return false;
    }

    /** A pick list in a dialog, since a PopupMenu's window always takes key focus: the item picked, by its index. */
    void pick(String title, List<String> items, java.util.function.IntConsumer picked) {
        new Look(this).setTitle(title).setItems(items.toArray(new String[0]), (d, i) -> picked.accept(i)).setNegativeButton("Cancel", null).show();
    }

    /** Is there a shown text box under this point of the screen? */
    static boolean textAt(android.view.View v, int x, int y) {
        if (v.getVisibility() != android.view.View.VISIBLE) return false;
        int[] at = new int[2];
        v.getLocationOnScreen(at);
        if (x < at[0] || y < at[1] || x >= at[0] + v.getWidth() || y >= at[1] + v.getHeight()) return false;
        if (v instanceof android.widget.EditText) return true;
        if (v instanceof android.view.ViewGroup) {
            android.view.ViewGroup g = (android.view.ViewGroup) v;
            for (int i = 0; i < g.getChildCount(); i++) if (textAt(g.getChildAt(i), x, y)) return true;
        }
        return false;
    }

    void loadFilters() {
        filters = game.filters == null ? new Filters() : new Filters(game.filters, game.methods, game.types, game.times);
        if (prefs.contains(filtersKey())) filters.decode(prefs.getString(filtersKey(), null));
        else if (game.builtIn()) filters.season.set(prefs.getString("season", Filters.SEASONS[0]), Filters.ONLY); // a season is picked from the start
        else filters.clear();
    }

    /** Each game keeps its own filters. PokeMMO's keep the key they had before there were other games. */
    static String filtersKey() { return game.builtIn() ? "filters" : "filters:" + game.id; }

    Dex dex() {
        if (dex == null) {
            if (game.builtIn()) {
                File db = copyDb("dex.db", "dex.db", readAsset("dex.version"));
                dex = new Dex(SQLiteDatabase.openDatabase(db.getPath(), null, SQLiteDatabase.OPEN_READONLY), path -> Regions.open(getApplicationContext(), path));
            } else {
                File dir = game.dir, ver = new File(dir, version()); // a version holds its own dex.db, and sprites if they differ
                File sprites = new File(ver, "sprites").isDirectory() ? ver : dir;
                dex = new Dex(SQLiteDatabase.openDatabase(new File(ver, "dex.db").getPath(), null, SQLiteDatabase.OPEN_READONLY),
                        path -> new FileInputStream(new File(path.startsWith("sprites/") ? sprites : dir, path)));
            }
        }
        return dex;
    }

    /** The open game's version folder ("" for its first, at the pack's root), as picked in Options. */
    static String version() {
        String v = prefs.getString("version:" + game.id, "");
        for (String[] x : game.versions) if (x[0].equals(v)) return v;
        return ""; // a version the pack no longer has
    }

    /** The story checklist is PokeMMO's alone. */
    static boolean hasChecklist() { return game.builtIn(); }

    /** Does the open game have this tab ("checklist", "map", "dex", "wild", "items", "filters")? */
    boolean hasTab(String key) { return game.tabs.contains(key) && (!key.equals("map") || dex().hasMaps()); }

    /** The top-screen layouts this game has the data for: Hunt needs a map or an Atlas, Story needs the checklist. */
    List<String[]> layouts() {
        List<String[]> out = new ArrayList<>();
        for (String[] l : MainActivity.LAYOUTS)
            if (!(l[0].equals("Hunt") && !hasTab("map") && !hasTab("atlas")) && !(l[0].equals("Story") && !hasTab("checklist"))
                    && !(l[0].equals("Area") && !hasTab("wild"))) out.add(l);
        return out;
    }

    /** The app Swap screens trades places with for this game, or null until one is picked in Options. */
    static String swapApp() { return prefs.getString("swapApp:" + game.id, game.builtIn() ? GAME : null); }

    /** Opens a game (or reopens this one after an update): its data, filters and tabs replace these in both windows. */
    void switchGame(Game g) {
        prefs.edit().putString("game", g.id).apply();
        game = g;
        Stats.opened(g.id);
        dex = null; // shortcut: the old database is left to be collected, not closed, since a screen may still draw from it once
        loadFilters();
        if (top != null) top.finish(); // its layout may need data the new game doesn't have
        if (main != null) main.recreate();
    }

    /**
     * Copies a database out of the APK so SQLite can open it. With a version, it is copied again whenever the
     * bundled version changes; without one it is copied once.
     */
    File copyDb(String asset, String name, String version) {
        File f = getDatabasePath(name);
        String key = "version:" + name;
        if (f.exists() && (version == null || version.equals(prefs.getString(key, null)))) return f;
        f.getParentFile().mkdirs();
        try (InputStream in = getAssets().open(asset); OutputStream out = new FileOutputStream(f)) {
            byte[] buf = new byte[65536];
            int n;
            while ((n = in.read(buf)) > 0) out.write(buf, 0, n);
        } catch (IOException e) {
            f.delete(); // never leave a half-copied database behind
            throw new RuntimeException(e);
        }
        if (version != null) prefs.edit().putString(key, version).apply();
        return f;
    }

    String readAsset(String name) {
        try (InputStream in = getAssets().open(name)) {
            byte[] buf = new byte[256];
            int n = in.read(buf);
            return new String(buf, 0, Math.max(n, 0), "UTF-8").trim();
        } catch (IOException e) {
            throw new RuntimeException(e);
        }
    }

    // ---------- what each window does with a link, and with a change made in the other window ----------

    // ---------- Back: where links have taken this window, until its menu (or layout strip) is used ----------

    /** How to put back each screen a link took this window away from, newest first. */
    final java.util.ArrayDeque<Runnable> trail = new java.util.ArrayDeque<>();

    /** A link is about to change what this window shows: remember how to put it back. */
    void leaving() {
        trail.push(snapshot());
        while (trail.size() > 40) trail.removeLast();
        trailChanged();
    }

    /** Back: the screen the last link left, if there is one. */
    boolean backTrail() {
        Runnable r = trail.poll();
        if (r == null) return false;
        r.run();
        trailChanged();
        return true;
    }

    void clearTrail() {
        if (trail.isEmpty()) return;
        trail.clear();
        trailChanged();
    }

    /** What this window shows now, as something that puts it back. */
    abstract Runnable snapshot();

    /** The trail grew or shrank: show or hide Back. */
    void trailChanged() { }

    /** Jump the map to one place (from a location row or a checklist heading). */
    abstract void openOnMap(Dex.Place place);

    /** Light up every place a Pokémon is found (from its entry). */
    abstract void showMonOnMap(Dex.Mon m);

    /** Open a Pokémon's entry at one place (from a list of the Pokémon there). */
    abstract void openEntry(Dex.Mon m, String locKey);

    /** Show one area in a guide's Wild Encounters (from a row of a Pokémon's entry). */
    void openArea(String area) { }

    /** Does openArea show the area's map (the top screen, outside Area) rather than its Wild Encounters tables? */
    boolean areaOpensMap() { return false; }

    /** Something shared changed. own is true in the window where the change was made. */
    abstract void onShared(boolean checklist, boolean own);

    /** A PokeMMO region's maps were downloaded or removed (Regions.changed): the maps on show look again. */
    abstract void regionsChanged();

    /**
     * The map asks this when a place is tapped (null when it is cleared). Return true if another pane lists that
     * place's Pokémon, so the map doesn't need its own side panel.
     */
    boolean placePicked(Dex.Shape place) { return false; }

    /** Does another pane list the Pokémon of the place the map or Atlas has picked (Hunt on the top screen)? */
    boolean listsPlaceMons() { return false; }

    /** The Atlas tells this which map is open (null for a whole region) and its encounter places as a Dex scope key
     *  (AtlasScreen.placeKey), so another pane can list their Pokémon. */
    void atlasPicked(String title, String placeKey) { }

    /** A screen calls this for each top bar it builds, so the top window can add its pane button. */
    void addPaneButtons(LinearLayout bar, Object screen) { }

    /** Every change to the shared filters comes through here: it is saved and both windows redraw. */
    void filtersChanged() {
        prefs.edit().putString(filtersKey(), filters.encode()).apply();
        tellBoth(false);
    }

    // ---------- caught ticks: one set per game, shared by every list, the Pokédex and its entries ----------

    private static java.util.Set<Integer> caught;
    private static String caughtOf;

    /** Whose ticks are open: PokeMMO's follow the checklist's player; a guide's are its own, and each game version's
     *  apart (not each encounter mode's), like separate saves. */
    static String caughtSave() {
        if (game.builtIn()) return "pokemmo:" + prefs.getLong("user", -1);
        String v = version();
        return v.isEmpty() || game.versionsTitle.toLowerCase(java.util.Locale.US).contains("mode") ? game.id : game.id + ":" + v;
    }

    static boolean caught(int mon) {
        String of = caughtSave();
        if (!of.equals(caughtOf)) {
            caught = new java.util.HashSet<>();
            try (android.database.Cursor c = save.rawQuery("SELECT mon FROM caught WHERE save = ?", new String[]{of})) {
                while (c.moveToNext()) caught.add(c.getInt(0));
            }
            caughtOf = of;
        }
        return caught.contains(mon);
    }

    void toggleCaught(Dex.Mon m) {
        boolean now = !caught(m.id);
        if (now) save.execSQL("INSERT OR IGNORE INTO caught VALUES (?, ?)", new Object[]{caughtOf, m.id});
        else save.execSQL("DELETE FROM caught WHERE save = ? AND mon = ?", new Object[]{caughtOf, m.id});
        if (now) caught.add(m.id); else caught.remove(m.id);
        for (Base w : new Base[]{main, top}) if (w != null) redrawCaught(w.getWindow().getDecorView());
    }

    /** Ticks these Pokémon, as a save file has them caught. Never unticks. */
    void addCaught(java.util.Collection<Integer> ids) {
        caught(0); // loads the open guide's ticks
        for (int id : ids) if (caught.add(id)) save.execSQL("INSERT OR IGNORE INTO caught VALUES (?, ?)", new Object[]{caughtOf, id});
        for (Base w : new Base[]{main, top}) if (w != null) redrawCaught(w.getWindow().getDecorView());
    }

    /** Every list redraws its rows where they are (no refilter, so nothing scrolls), and every Caught chip restyles. */
    private void redrawCaught(android.view.View v) {
        if (v instanceof android.widget.AdapterView) {
            android.widget.Adapter ad = ((android.widget.AdapterView<?>) v).getAdapter();
            if (ad instanceof android.widget.HeaderViewListAdapter) ad = ((android.widget.HeaderViewListAdapter) ad).getWrappedAdapter();
            if (ad instanceof android.widget.BaseAdapter) ((android.widget.BaseAdapter) ad).notifyDataSetChanged();
        } else if (v.getTag() instanceof android.widget.BaseAdapter) { // the Atlas lays its rows out without a list
            ((android.widget.BaseAdapter) v.getTag()).notifyDataSetChanged();
            return;
        } else if (v.getTag() instanceof Dex.Mon) {
            styleChip((TextView) v, caught(((Dex.Mon) v.getTag()).id) ? Filters.ONLY : Filters.OFF);
        }
        if (v instanceof android.view.ViewGroup)
            for (int i = 0; i < ((android.view.ViewGroup) v).getChildCount(); i++) redrawCaught(((android.view.ViewGroup) v).getChildAt(i));
    }

    /** An entry's Caught chip, lit when the Pokémon is ticked. */
    TextView caughtChip(Dex.Mon m) {
        TextView t = chip("Caught", caught(m.id) ? Filters.ONLY : Filters.OFF);
        t.setTag(m);
        t.setOnClickListener(v -> toggleCaught(m));
        return t;
    }

    /**
     * A sprite in a list of the Pokémon somewhere: a tick in its corner when caught, a faint ring when not, and
     * tapping it (tappable) ticks or unticks. The rest of the row still opens the entry.
     */
    void markCaught(android.widget.ImageView img, Dex.Mon m, boolean tappable) {
        boolean on = caught(m.id);
        img.setForeground(on || tappable ? new Tick(on, dp(1)) : null);
        if (!tappable) return;
        img.setContentDescription(m.name + (on ? ", caught. Tap to untick" : ". Tap to tick as caught"));
        img.setOnClickListener(v -> toggleCaught(m));
    }

    /** The tick in a sprite's top right corner. */
    static final class Tick extends android.graphics.drawable.Drawable {
        final boolean on;
        final float px;
        final Paint p = new Paint(Paint.ANTI_ALIAS_FLAG);

        Tick(boolean on, float px) { this.on = on; this.px = px; }

        @Override public void draw(android.graphics.Canvas c) {
            android.graphics.Rect b = getBounds();
            float r = b.width() * 0.17f, x = b.right - r - px, y = b.top + r + px;
            p.setStyle(on ? Paint.Style.FILL : Paint.Style.STROKE);
            p.setStrokeWidth(1.5f * px);
            p.setColor(on ? MainActivity.TEAL : 0x99E6E6E6);
            c.drawCircle(x, y, r, p);
            if (!on) return;
            p.setStyle(Paint.Style.STROKE);
            p.setStrokeWidth(Math.max(2 * px, r * 0.28f));
            p.setStrokeCap(Paint.Cap.ROUND);
            p.setColor(MainActivity.BAR);
            android.graphics.Path tick = new android.graphics.Path();
            tick.moveTo(x - r * 0.5f, y);
            tick.lineTo(x - r * 0.12f, y + r * 0.4f);
            tick.lineTo(x + r * 0.5f, y - r * 0.35f);
            c.drawPath(tick, p);
        }

        @Override public void setAlpha(int a) { }
        @Override public void setColorFilter(android.graphics.ColorFilter f) { }
        @Override public int getOpacity() { return android.graphics.PixelFormat.TRANSLUCENT; }
    }

    /** A step was ticked or unticked. */
    void checklistChanged() { tellBoth(true); }

    private void tellBoth(boolean checklist) {
        if (main != null) main.onShared(checklist, main == this);
        if (top != null) top.onShared(checklist, top == this);
    }

    // ---------- the two screens ----------

    int displayId() { return getWindowManager().getDefaultDisplay().getDisplayId(); }

    /** The Thor's big (top) screen, or its small (bottom) one. -1 if there is only one screen. */
    int screen(boolean big) {
        Display[] all = ((DisplayManager) getSystemService(DISPLAY_SERVICE)).getDisplays();
        if (all.length < 2) return -1;
        Display pick = all[0];
        for (Display d : all) if (big ? area(d) > area(pick) : area(d) < area(pick)) pick = d;
        return pick.getDisplayId();
    }

    private static long area(Display d) {
        // the panel's own resolution. getRealSize() answers for the window that asks: from the tabs on the top screen
        // it made both screens look the same size, and Swap screens sent this app to the screen it was already on.
        Display.Mode m = d.getMode();
        return (long) m.getPhysicalWidth() * m.getPhysicalHeight();
    }

    /** Exactly what a home-screen icon sends. PokeMMO kills itself if its activity is started any other way. */
    Intent launcherIntent(String pkg) {
        Intent i = getPackageManager().getLaunchIntentForPackage(pkg);
        return i == null ? null : i.addFlags(Intent.FLAG_ACTIVITY_RESET_TASK_IF_NEEDED);
    }

    /** Brings an app (ours or the game) to the front of one screen, moving it there if it is on the other. */
    boolean bringTo(String pkg, int display) {
        Intent i = pkg == null ? null : launcherIntent(pkg);
        // an emulator: its game screen, so a game a frontend started moves across (PokeMMO only starts from its icon)
        if (i != null && !pkg.equals(getPackageName()) && !pkg.equals(GAME)) {
            Intent game = GameScreen.forApp(this, pkg);
            if (game != null) i = game;
        }
        if (pkg == null) toast("Pick the app to swap with in Options");
        if (i == null || display < 0) return false;
        try {
            startActivity(i, ActivityOptions.makeBasic().setLaunchDisplayId(display).toBundle());
            // shortcut: where the game is gets remembered, not asked for (an app can't see another app's windows);
            // it goes stale if the game is moved by other means
            if (!pkg.equals(getPackageName())) prefs.edit().putBoolean("gameOnSmall", display == screen(false)).apply();
            return true;
        } catch (RuntimeException e) {
            toast("Couldn't move it: " + e.getMessage());
            return false;
        }
    }

    // ---------- small view helpers ----------

    int dp(int v) { return Math.round(v * getResources().getDisplayMetrics().density); }

    LinearLayout vbox() { LinearLayout l = new LinearLayout(this); l.setOrientation(LinearLayout.VERTICAL); return l; }

    LinearLayout hbox() { LinearLayout l = new LinearLayout(this); l.setOrientation(LinearLayout.HORIZONTAL); return l; }

    TextView label(String s, int sp, boolean bold, int topDp) {
        TextView t = new TextView(this);
        t.setText(s);
        t.setTextSize(sp);
        if (bold) t.setTypeface(Typeface.DEFAULT_BOLD);
        if (topDp > 0) t.setPadding(0, dp(topDp), 0, dp(4));
        return t;
    }

    Button button(String s) { Button b = new Button(this); b.setText(s); b.setAllCaps(false); return b; }

    /** A filter chip in one of its three states: off (outlined), show only (filled), hide (red, struck through). */
    TextView chip(String text, int state) {
        TextView t = label(text, 13, false, 0);
        t.setPadding(dp(11), dp(6), dp(11), dp(6));
        styleChip(t, state);
        return t;
    }

    void styleChip(TextView t, int state) {
        GradientDrawable g = new GradientDrawable();
        g.setCornerRadius(dp(17));
        g.setColor(state == Filters.ONLY ? MainActivity.ACCENT : state == Filters.HIDE ? 0x24EF5350 : 0x00000000);
        g.setStroke(dp(1), state == Filters.ONLY ? MainActivity.ACCENT : state == Filters.HIDE ? 0xFFEF5350 : 0xFF8A8A8A);
        t.setBackground(g);
        t.setTextColor(state == Filters.ONLY ? MainActivity.BAR : state == Filters.HIDE ? 0xFFEF9A9A : 0xFFE6E6E6);
        t.setTypeface(state == Filters.ONLY ? Typeface.DEFAULT_BOLD : Typeface.DEFAULT);
        t.setPaintFlags(state == Filters.HIDE ? t.getPaintFlags() | Paint.STRIKE_THRU_TEXT_FLAG : t.getPaintFlags() & ~Paint.STRIKE_THRU_TEXT_FLAG);
    }

    GradientDrawable rounded(int color, int radiusDp) {
        GradientDrawable g = new GradientDrawable();
        g.setColor(color);
        g.setCornerRadius(dp(radiusDp));
        return g;
    }

    /** Marks one of a pair of buttons as the picked one. */
    void toggle(Button b, boolean on) {
        b.setBackgroundTintList(ColorStateList.valueOf(on ? MainActivity.ACCENT : 0xFF5A595B)); // the grey is the theme's normal button colour
        b.setTextColor(on ? MainActivity.BAR : 0xFFFFFFFF);
    }

    void toast(String s) { Toast.makeText(this, s, Toast.LENGTH_SHORT).show(); }

    /** Android's dialog in ThorDex's own look: the sheets' rounded dark panel, and sentence-case accent buttons. */
    static final class Look extends android.app.AlertDialog.Builder {
        final Base a;

        Look(Base a) { super(a); this.a = a; }

        android.content.DialogInterface.OnCancelListener cancel; // the caller's, called after noting the time

        @Override public Look setOnCancelListener(android.content.DialogInterface.OnCancelListener l) { cancel = l; return this; }

        @Override public android.app.AlertDialog create() {
            android.app.AlertDialog d = super.create();
            d.getWindow().setBackgroundDrawable(a.rounded(MainActivity.PANE, 8));
            a.openDialog(); // drops closed ones
            a.dialogs.add(d);
            a.padFlags(d); // before it shows: a tap on it must already leave the controller on the game
            if (cancel != null) d.setOnCancelListener(cancel);
            // note a tap outside as the dialog gets it (ACTION_OUTSIDE): it closes before the window under it sees the tap
            android.view.Window.Callback cb = d.getWindow().getCallback();
            d.getWindow().setCallback((android.view.Window.Callback) java.lang.reflect.Proxy.newProxyInstance(Base.class.getClassLoader(),
                    new Class<?>[]{android.view.Window.Callback.class}, (p, m, args) -> {
                        if (m.getName().equals("dispatchTouchEvent") && ((android.view.MotionEvent) args[0]).getActionMasked() == android.view.MotionEvent.ACTION_OUTSIDE)
                            a.outsideDown = ((android.view.MotionEvent) args[0]).getDownTime();
                        try { return m.invoke(cb, args); } catch (java.lang.reflect.InvocationTargetException t) { throw t.getCause(); }
                    }));
            d.setOnKeyListener((x, k, e) -> a.keepPad() && (android.view.KeyEvent.isGamepadButton(k)
                    || k >= android.view.KeyEvent.KEYCODE_DPAD_UP && k <= android.view.KeyEvent.KEYCODE_DPAD_CENTER)); // as in the window
            d.setOnShowListener(x -> {
                a.padFlags(d); // again, now its views are there: a text box lets it take focus
                for (int which : new int[]{android.app.AlertDialog.BUTTON_POSITIVE, android.app.AlertDialog.BUTTON_NEGATIVE, android.app.AlertDialog.BUTTON_NEUTRAL}) {
                    Button b = d.getButton(which);
                    if (b == null) continue;
                    b.setAllCaps(false);
                    b.setTextColor(MainActivity.ACCENT);
                    b.setDefaultFocusHighlightEnabled(false); // no grey block behind the main button
                }
            });
            return d;
        }
    }
}
