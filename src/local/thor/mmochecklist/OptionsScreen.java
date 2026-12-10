package local.thor.mmochecklist;

import android.app.AlertDialog;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.content.pm.ResolveInfo;
import android.graphics.drawable.GradientDrawable;
import android.view.Gravity;
import android.view.ViewGroup;
import android.widget.Button;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.TextView;

import java.util.ArrayList;
import java.util.List;

/** The Options tab: which game is open, the app Swap screens trades places with, the checklist's character, updates. */
final class OptionsScreen {
    static final int MATCH = ViewGroup.LayoutParams.MATCH_PARENT, WRAP = ViewGroup.LayoutParams.WRAP_CONTENT;

    final MainActivity a;
    final LinearLayout root, body;

    OptionsScreen(MainActivity a) {
        this.a = a;
        root = a.vbox();
        LinearLayout bar = a.hbox();
        bar.setGravity(Gravity.CENTER_VERTICAL);
        bar.setPadding(a.dp(16), a.dp(6), a.dp(8), a.dp(6));
        bar.setBackgroundColor(MainActivity.BAR);
        bar.addView(a.label("Options", 20, true, 0), new LinearLayout.LayoutParams(0, WRAP, 1));
        bar.setMinimumHeight(a.dp(60)); // as tall as the other tabs' bars, which hold buttons (138px on the Thor)
        root.addView(bar);
        ScrollView scroll = new ScrollView(a);
        body = a.vbox();
        body.setPadding(a.dp(16), a.dp(4), a.dp(16), a.dp(16));
        scroll.addView(body);
        root.addView(scroll, new LinearLayout.LayoutParams(MATCH, 0, 1));
        refresh();
    }

    void refresh() {
        body.removeAllViews();

        body.addView(title("GAME"));
        for (Game g : Game.installed(a.getFilesDir())) {
            boolean on = g.id.equals(Base.game.id);
            body.addView(row(g.name, g.builtIn() ? "Built in" : g.platform.isEmpty() ? "Guide" : g.platform.toUpperCase(java.util.Locale.US), on ? "on now" : null,
                    on, () -> { if (!on) a.switchGame(g); }));
        }
        body.addView(row("Add a guide", "Download PokeMMO's maps, or guides for more games", null, false, () -> new AddGuides(a, false)));
        if (Game.installed(a.getFilesDir()).size() > 1 || !downloadedMaps().isEmpty())
            body.addView(row("Remove a guide", "Delete a downloaded guide or region's maps to free space", null, false, this::pickRemove));

        if (Base.game.versions.size() > 1) {
            body.addView(title(Base.game.versionsTitle.toUpperCase(java.util.Locale.US)));
            for (String[] v : Base.game.versions) {
                boolean on = v[0].equals(Base.version());
                String what = v[2].isEmpty() ? "Types, stats, abilities, moves and sprites as the " + v[1] + " version has them" : v[2];
                body.addView(row(v[1], what, on ? "on now" : null, on, () -> {
                    if (on) return;
                    Base.prefs.edit().putString("version:" + Base.game.id, v[0]).apply();
                    a.switchGame(Base.game); // reopens the game with that version's data
                }));
            }
        }

        body.addView(title("SWAP SCREENS WITH"));
        String pkg = Base.swapApp();
        body.addView(row(pkg == null ? "Not picked yet" : appName(pkg), "Swap screens trades places with this app while " + Base.game.name
                + " is open. Pick the emulator, not a launcher: the game runs inside the emulator.", pkg == null ? "Choose" : "Change", false, this::pickApp));

        body.addView(title("CONTROLLER"));
        body.addView(row("Keep controls on the game", "Tapping ThorDex leaves the controller on your game. Right after ThorDex opens, or while you "
                + "type in a search box, ThorDex has it, and its buttons do nothing: tap the game once to get it back.", Base.keepPad() ? "On" : "Off", false, () -> {
            Base.prefs.edit().putBoolean("keepPad", !Base.keepPad()).apply();
            for (Base w : new Base[]{Base.main, Base.top}) if (w != null) w.setTakesPad(!Base.keepPad() || w.topResumed); // the focused screen's window lets go when focus does
            refresh();
        }));

        if (!Base.game.builtIn()) {
            body.addView(title("SAVE FILE"));
            String cant = Saves.cant(a.dex()), file = Saves.linkedName();
            if (cant != null) body.addView(row("Read your save file", cant, null, false, () -> {}));
            else {
                body.addView(row("Save file", file == null ? "Ticks what your save has caught. Pick the .sav or .srm file your emulator "
                        + "keeps for " + Base.game.name + "." : "Reads " + file + " whenever your emulator saves it, and ticks what it has caught.",
                        file == null ? "Choose" : "Change", false, () -> Saves.pick(a)));
                if (file != null) {
                    String read = Saves.lastRead();
                    body.addView(row("Read it now", read == null ? "Not read yet" : read, null, false, () -> Saves.quietly(a, true)));
                    body.addView(row("Stop reading it", "Keeps the ticks you have", null, false, () -> { Saves.unlink(a); refresh(); }));
                }
            }
        }

        if (Base.hasChecklist()) {
            body.addView(title("CHECKLIST"));
            body.addView(row("Character and region", "Pick or add a character and the region you're playing", null, false, () -> {
                a.selectTab(MainActivity.TAB_CHECKLIST);
                a.showStart();
            }));
        }

        body.addView(title("APP"));
        LinearLayout version = a.hbox();
        version.setGravity(Gravity.CENTER_VERTICAL);
        TextView v = a.label("ThorDex " + Updater.installedName(a), 16, false, 0);
        version.addView(v, new LinearLayout.LayoutParams(0, WRAP, 1));
        Button check = a.button("Check for updates");
        check.setOnClickListener(x -> a.updater.check(true));
        version.addView(check);
        body.addView(version);
        body.addView(row("What's new", "The changes in each version", null, false, () -> WhatsNew.showAll(a)));
        body.addView(row("Share usage stats", "Anonymous: app version, device, guides opened and crashes, once a day", Stats.on() ? "On" : "Off", false,
                () -> Stats.ask(a, this::refresh)));
        body.addView(row("Report a problem", "Something wrong in the " + Base.game.name + " guide? Email us", null, false, this::report));
        if (!Base.game.credit.isEmpty()) {
            TextView credit = a.label(Base.game.credit, 13, false, 8);
            credit.setAlpha(0.6f);
            body.addView(credit);
        }
    }

    static final String SUPPORT = "help@getthordex.com";

    /** An email to help@getthordex.com, its subject and body filled in with the open guide and both versions, so a
     *  report says which guide and pack it's about without the user looking them up. */
    void report() {
        Game g = Base.game;
        String body = "Guide: " + g.name + " (" + g.id + (g.builtIn() ? ", built in" : ", pack " + g.version) + ")\n"
                + "App: ThorDex " + Updater.installedName(a) + "\n\nWhat's wrong (which tab, map, Pokémon or item):\n\n";
        String subject = "ThorDex: " + g.name;
        // mailto is an opaque uri (Uri.Builder drops its query), so the query is written out; some apps read the extras instead
        android.net.Uri uri = android.net.Uri.parse("mailto:" + SUPPORT + "?subject=" + android.net.Uri.encode(subject) + "&body=" + android.net.Uri.encode(body));
        try {
            a.startActivity(new Intent(Intent.ACTION_SENDTO, uri).putExtra(Intent.EXTRA_SUBJECT, subject).putExtra(Intent.EXTRA_TEXT, body));
        } catch (android.content.ActivityNotFoundException e) {
            // the Thor has no email app out of the box: hand over the details to paste into a webmail
            ((android.content.ClipboardManager) a.getSystemService(android.content.Context.CLIPBOARD_SERVICE))
                    .setPrimaryClip(android.content.ClipData.newPlainText(subject, subject + "\n\n" + body));
            android.widget.Toast.makeText(a, "No email app. The guide and versions are copied: email them to " + SUPPORT, android.widget.Toast.LENGTH_LONG).show();
        }
    }

    /** Every app with a home-screen icon, by name; picking one saves it for the open game. */
    void pickApp() {
        PackageManager pm = a.getPackageManager();
        List<ResolveInfo> found = pm.queryIntentActivities(new Intent(Intent.ACTION_MAIN).addCategory(Intent.CATEGORY_LAUNCHER), 0);
        List<String[]> apps = new ArrayList<>(); // name, package
        for (ResolveInfo r : found) {
            String p = r.activityInfo.packageName;
            if (p.equals(a.getPackageName())) continue;
            boolean seen = false;
            for (String[] x : apps) if (x[1].equals(p)) seen = true;
            if (!seen) apps.add(new String[]{r.loadLabel(pm).toString(), p});
        }
        apps.sort((x, y) -> x[0].compareToIgnoreCase(y[0]));
        String[] names = new String[apps.size()];
        for (int i = 0; i < names.length; i++) names[i] = apps.get(i)[0];
        new Base.Look(a)
                .setTitle("Swap screens with")
                .setItems(names, (d, i) -> {
                    Base.prefs.edit().putString("swapApp:" + Base.game.id, apps.get(i)[1]).apply();
                    refresh();
                    if (!apps.get(i)[1].equals(Base.GAME) && !GameScreen.hasUsageAccess(a)) offerUsageAccess();
                })
                .setNegativeButton("Cancel", null)
                .show();
    }

    List<Regions.Region> downloadedMaps() {
        List<Regions.Region> out = new ArrayList<>();
        for (Regions.Region r : Regions.all(a)) if (Regions.has(a, r)) out.add(r);
        return out;
    }

    /** PokeMMO's downloaded region maps, then every downloaded guide by name (PokeMMO is built in and stays); picking one asks
     *  before removing it. */
    void pickRemove() {
        List<Regions.Region> maps = downloadedMaps();
        List<Game> packs = Game.installed(a.getFilesDir());
        packs.remove(0); // the built-in game
        String[] names = new String[maps.size() + packs.size()];
        for (int i = 0; i < maps.size(); i++) names[i] = "PokeMMO maps: " + maps.get(i).name + " (" + Packs.size(maps.get(i).size) + ")";
        for (int i = 0; i < packs.size(); i++) names[maps.size() + i] = packs.get(i).name;
        new Base.Look(a)
                .setTitle("Remove a guide")
                .setItems(names, (d, i) -> { if (i < maps.size()) confirmRemove(maps.get(i)); else confirmRemove(packs.get(i - maps.size())); })
                .setNegativeButton("Cancel", null)
                .show();
    }

    void confirmRemove(Regions.Region r) {
        new Base.Look(a)
                .setTitle("Remove the " + r.name + " maps?")
                .setMessage("This frees " + Packs.size(r.size) + ". You can download them again from the Atlas or the Map tab.")
                .setPositiveButton("Remove", (d, w) -> {
                    Packs.delete(Regions.dir(a, r.id));
                    a.toast(r.name + " maps removed");
                    Regions.changed(); // the maps on show offer the download, and this list redraws
                })
                .setNegativeButton("Cancel", null)
                .show();
    }

    void confirmRemove(Game g) {
        new Base.Look(a)
                .setTitle("Remove " + g.name + "?")
                .setMessage("Its downloaded files and its settings here (filters, game version, Swap screens app) are deleted. "
                        + (Packs.paused(g.id) ? "New downloads of this guide are paused for now, so you can't download it again until they're back."
                                : "You can download it again from Add a guide."))
                .setPositiveButton("Remove", (d, w) -> remove(g))
                .setNegativeButton("Cancel", null)
                .show();
    }

    /** An open guide is closed first, so nothing is left reading files that are gone. */
    void remove(Game g) {
        if (g.id.equals(Base.game.id)) {
            Game next = null; // another downloaded guide, or PokeMMO if there is none
            for (Game o : Game.installed(a.getFilesDir())) if (!o.builtIn() && !o.id.equals(g.id) && next == null) next = o;
            a.switchGame(next != null ? next : Game.find(Game.installed(a.getFilesDir()), Game.BUILT_IN));
        }
        Packs.delete(g.dir);
        Base.prefs.edit().remove("filters:" + g.id).remove("version:" + g.id).remove("swapApp:" + g.id).apply();
        a.toast(g.name + " removed");
        refresh();
    }

    /** Asks once per pick: with usage access, Swap screens finds the game in any emulator; without it, ThorDex guesses. */
    void offerUsageAccess() {
        new Base.Look(a)
                .setTitle("Find your game in the emulator?")
                .setMessage("For Swap screens to bring your running game across, ThorDex needs to see which screen of the emulator "
                        + "it's on. Android calls this Usage access: turn it on for ThorDex on the next screen.\n\n"
                        + "Without it, ThorDex asks the emulator which screen opens games. That works with most emulators.")
                .setPositiveButton("Open settings", (d, w) -> {
                    Intent own = new Intent(android.provider.Settings.ACTION_USAGE_ACCESS_SETTINGS, android.net.Uri.parse("package:" + a.getPackageName()));
                    try {
                        a.startActivity(own); // straight to ThorDex's switch (works on the Thor's Android 13)
                    } catch (android.content.ActivityNotFoundException e) {
                        a.startActivity(new Intent(android.provider.Settings.ACTION_USAGE_ACCESS_SETTINGS)); // the list of apps
                    }
                })
                .setNegativeButton("Not now", null)
                .show();
    }

    String appName(String pkg) {
        try {
            PackageManager pm = a.getPackageManager();
            return pm.getApplicationLabel(pm.getApplicationInfo(pkg, 0)).toString();
        } catch (PackageManager.NameNotFoundException e) {
            return pkg + " (not installed)";
        }
    }

    TextView title(String s) {
        TextView t = a.label(s, 15, true, 16);
        t.setTextColor(MainActivity.ACCENT);
        return t;
    }

    /** A row in the Screens sheet's style: name, what it is, and a note or action on the right. */
    LinearLayout row(String name, String what, String right, boolean on, Runnable tap) {
        LinearLayout row = a.hbox();
        row.setGravity(Gravity.CENTER_VERTICAL);
        row.setPadding(a.dp(10), a.dp(8), a.dp(10), a.dp(8));
        GradientDrawable bg = a.rounded(on ? MainActivity.PICKED : DexScreen.TILE, 4);
        if (on) bg.setStroke(a.dp(2), MainActivity.ACCENT);
        row.setBackground(bg);
        LinearLayout text = a.vbox();
        TextView n = a.label(name, 16, true, 0);
        n.setTextColor(DexScreen.WHITE);
        text.addView(n);
        TextView w = a.label(what, 13, false, 0);
        w.setAlpha(0.6f);
        text.addView(w);
        row.addView(text, new LinearLayout.LayoutParams(0, WRAP, 1));
        if (right != null) {
            TextView r = a.label(right, 13, true, 0);
            r.setTextColor(MainActivity.ACCENT);
            r.setPadding(a.dp(12), 0, 0, 0);
            row.addView(r);
        }
        row.setOnClickListener(x -> tap.run());
        LinearLayout.LayoutParams at = new LinearLayout.LayoutParams(MATCH, WRAP);
        at.topMargin = a.dp(6);
        row.setLayoutParams(at);
        return row;
    }
}
