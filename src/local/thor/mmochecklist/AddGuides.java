package local.thor.mmochecklist;

import android.app.AlertDialog;
import android.content.Intent;
import android.view.Gravity;
import android.view.View;
import android.view.ViewGroup;
import android.widget.Button;
import android.widget.CheckBox;
import android.widget.LinearLayout;
import android.widget.ProgressBar;
import android.widget.ScrollView;
import android.widget.TextView;

import java.util.ArrayList;
import java.util.List;

/**
 * The sheet that lists the guides in packs.json and installs the ticked ones: PokeMMO's region maps first, then the other
 * games. It opens by itself on first launch, from Options → Add a guide, and from a map's Download button.
 */
final class AddGuides {
    static final int MATCH = ViewGroup.LayoutParams.MATCH_PARENT, WRAP = ViewGroup.LayoutParams.WRAP_CONTENT;

    final Base a;
    final AlertDialog dialog;
    final LinearLayout list;
    final TextView status;
    final ProgressBar bar;
    final Button install, close;
    final List<CheckBox> boxes = new ArrayList<>();
    final List<Packs.Pack> offered = new ArrayList<>();
    final List<String> updateNow; // ids to tick and install as soon as the list loads (from the Guide updates offer)
    Runnable onClose; // run when the sheet closes, however
    boolean started; // a download began

    /** For testing: --es packsFeed http://127.0.0.1:PORT/packs.json (an empty value goes back to the real feed). */
    static void takeTestFeed(Intent i) {
        String feed = i == null ? null : i.getStringExtra("packsFeed");
        if (feed != null) {
            if (feed.isEmpty()) Base.prefs.edit().remove("packsFeed").apply();
            else if (feed.startsWith("http://127.0.0.1:") || feed.startsWith("http://localhost:")) Base.prefs.edit().putString("packsFeed", feed).putLong("packsChecked", 0).apply();
        }
        // --es testInstall <id>: install (or reinstall) that guide from the local feed and open it; never from the real feed
        String id = i == null ? null : i.getStringExtra("testInstall");
        if (i != null) i.removeExtra("testInstall"); // once: reopening the guide recreates the window with this intent
        testInstall = id != null && !Packs.feed().equals(Packs.FEED) ? id : null;
    }

    static String testInstall;

    /** First launch: offer the guides once, however the sheet is closed. */
    static void offerOnce(MainActivity a) {
        if (Base.prefs.getBoolean("guidesOffered", false)) return;
        Base.prefs.edit().putBoolean("guidesOffered", true).apply();
        new AddGuides(a, true);
    }

    /**
     * When the app opens (at most every 6 hours, like the app's own check): reads packs.json in the background and
     * offers any installed guide that has a newer version. Offline or failing, it only logs.
     */
    static void checkUpdates(MainActivity a) {
        long now = System.currentTimeMillis();
        if (now - Base.prefs.getLong("packsChecked", 0) < Updater.EVERY) return;
        String feed = Packs.feed();
        new Thread(() -> {
            List<Packs.Pack> found;
            try { found = Packs.list(feed); } catch (Exception e) { android.util.Log.w("ThorDex", "guide update check: " + e); return; }
            Base.prefs.edit().putLong("packsChecked", now).apply();
            java.util.Map<String, Integer> have = new java.util.HashMap<>(), offered = new java.util.LinkedHashMap<>();
            for (Game g : Game.installed(a.getFilesDir())) have.put(g.id, g.version);
            for (Regions.Region r : Regions.all(a)) if (Regions.has(a, r)) have.put(r.id, Regions.installed(a, r.id));
            for (Packs.Pack p : found) offered.put(p.id, p.version);
            List<String> ids = Packs.updates(have, offered), names = new ArrayList<>();
            if (ids.isEmpty()) return;
            for (Packs.Pack p : found) if (ids.contains(p.id)) names.add(p.name);
            a.runOnUiThread(() -> {
                MainActivity m = Base.main; // the live window: switching guides recreates it while this runs
                if (m == null || m.isFinishing()) return;
                new Base.Look(m)
                        .setTitle("Updates ready")
                        .setMessage(String.join(", ", names) + "\n\n" + (ids.size() == 1 ? "A newer version is" : "Newer versions are") + " ready to download. Your settings are kept.")
                        .setPositiveButton("Update", (d, w) -> new AddGuides(m, false, ids))
                        .setNegativeButton("Later", null)
                        .show();
            });
        }).start();
    }

    AddGuides(Base a, boolean firstLaunch) { this(a, firstLaunch, new ArrayList<>()); }

    AddGuides(Base a, boolean firstLaunch, List<String> updateNow) {
        this.a = a;
        this.updateNow = updateNow;
        LinearLayout sheet = a.vbox();
        sheet.setPadding(a.dp(12), a.dp(12), a.dp(12), a.dp(12));
        boolean maps = !updateNow.isEmpty();
        for (String id : updateNow) maps &= Regions.byId(a, id) != null;
        TextView title = a.label(firstLaunch ? "WHICH GUIDES DO YOU WANT?" : updateNow.isEmpty() ? "ADD A GUIDE" : maps ? "DOWNLOADING MAPS" : "UPDATING GUIDES", 15, true, 0);
        title.setTextColor(MainActivity.ACCENT);
        title.setPadding(0, 0, 0, a.dp(8));
        sheet.addView(title);
        if (firstLaunch) sheet.addView(dim(a.label("PokeMMO is built in, and its maps download a region at a time. Tick what you want; you can add more later in Options.", 13, false, 4)));
        ScrollView scroll = new ScrollView(a) { // a long list scrolls, at most 300dp tall, so the sheet keeps clear of the screen's edges
            @Override protected void onMeasure(int w, int h) { super.onMeasure(w, MeasureSpec.makeMeasureSpec(a.dp(300), MeasureSpec.AT_MOST)); }
        };
        scroll.setDefaultFocusHighlightEnabled(false); // no grey box over the list when a download starts by itself
        list = a.vbox();
        scroll.addView(list);
        sheet.addView(scroll, new LinearLayout.LayoutParams(MATCH, WRAP));
        status = dim(a.label("Loading the list of guides…", 13, false, 8));
        sheet.addView(status);
        bar = new ProgressBar(a, null, android.R.attr.progressBarStyleHorizontal);
        bar.setMax(1000);
        bar.setVisibility(View.GONE);
        sheet.addView(bar);
        LinearLayout actions = a.hbox();
        install = a.button("Download");
        close = a.button(firstLaunch ? "Not now" : "Close");
        a.toggle(install, true);
        canInstall(false);
        actions.addView(install);
        actions.addView(new View(a), new LinearLayout.LayoutParams(0, 0, 1));
        actions.addView(close);
        sheet.addView(actions);

        dialog = new Base.Look(a).setView(sheet).setCancelable(true).create();
        close.setOnClickListener(v -> dialog.dismiss());
        dialog.setOnDismissListener(d -> { if (onClose != null) onClose.run(); });
        install.setOnClickListener(v -> installTicked());
        dialog.getWindow().setBackgroundDrawable(a.rounded(MainActivity.PANE, 8)); // as the Screens sheet
        dialog.show();
        load();
    }

    void load() {
        String feed = Packs.feed();
        new Thread(() -> {
            List<Packs.Pack> found = null;
            String error = null;
            try { found = Packs.list(feed); } catch (Exception e) { error = Packs.why(e); }
            List<Packs.Pack> f = found;
            String err = error;
            a.runOnUiThread(() -> {
                if (a.isDestroyed() || !dialog.isShowing()) return; // its window was closed or rebuilt meanwhile
                if (err != null) { status.setText("Couldn't load the list of guides: " + err + "\nTry again later from Options → Add a guide."); return; }
                show(f);
            });
        }).start();
    }

    void show(List<Packs.Pack> packs) {
        List<Game> installed = Game.installed(a.getFilesDir());
        List<String> order = new ArrayList<>(); // PokeMMO's regions in the app's order (Kanto first), not by name
        for (Regions.Region r : Regions.all(a)) order.add(r.id);
        packs = new ArrayList<>(packs);
        packs.sort(java.util.Comparator.<Packs.Pack>comparingInt(p -> p.region ? order.indexOf(p.id) : Integer.MAX_VALUE)
                .thenComparing(p -> p.region ? "" : p.name.toLowerCase(java.util.Locale.ROOT))); // games by name, as the feed lists them: a paused one in its usual place
        for (Packs.Pack p : packs) {
            if (p.region && Regions.byId(a, p.id) == null) continue; // a region this version has no data for
            if (!updateNow.isEmpty() && !updateNow.contains(p.id)) continue; // opened to get these: only they are listed
            int have = p.region ? Regions.installed(a, p.id) : 0;
            boolean got = have > 0;
            for (Game g : installed) if (!p.region && g.id.equals(p.id)) { got = true; have = g.version; }
            String state = Packs.state(p.paused != null, got, have, p.version);
            boolean closed = state.equals("paused");
            CheckBox box = new CheckBox(a);
            box.setDefaultFocusHighlightEnabled(false);
            box.setText(p.name);
            box.setTextSize(16);
            box.setEnabled(!closed && (!got || have < p.version || p.id.equals(testInstall) || updateNow.contains(p.id))); // a map's panel: again
            if (p.id.equals(testInstall) || (updateNow.contains(p.id) && box.isEnabled())) box.setChecked(true);
            box.setOnCheckedChangeListener((b, on) -> canInstall(anyTicked()));
            LinearLayout row = a.hbox();
            row.setGravity(Gravity.CENTER_VERTICAL);
            row.setPadding(0, 0, a.dp(10), 0); // the sizes clear of the scrollbar
            row.addView(box, new LinearLayout.LayoutParams(0, WRAP, 1));
            row.addView(dim(a.label((p.platform.isEmpty() ? "" : p.platform.toUpperCase(java.util.Locale.US) + " · ") + Packs.size(p.size) + (state.isEmpty() ? "" : " · " + state), 13, false, 0)));
            if (closed) { // greyed, no box to tick: a tap says why
                box.setButtonTintList(android.content.res.ColorStateList.valueOf(0)); // invisible, so the name stays in line with the others
                box.setClickable(false);
                row.setAlpha(0.45f);
                row.setOnClickListener(v -> new Base.Look(a).setTitle(p.name).setMessage(p.paused).setPositiveButton("OK", null).show());
            }
            list.addView(row);
            boxes.add(box);
            offered.add(p);
        }
        status.setText(packs.isEmpty() ? "No guides to add yet." : "");
        status.setVisibility(packs.isEmpty() ? View.VISIBLE : View.GONE);
        if ((testInstall != null || !updateNow.isEmpty()) && anyTicked()) installTicked();
        else if (!updateNow.isEmpty()) { status.setText("That download isn't ready yet. Try again later."); status.setVisibility(View.VISIBLE); }
    }

    /** Disabled, the accent fill would still look pressable, so it fades too. */
    void canInstall(boolean on) {
        install.setEnabled(on);
        install.setAlpha(on ? 1 : 0.4f);
    }

    boolean anyTicked() {
        for (CheckBox b : boxes) if (b.isChecked()) return true;
        return false;
    }

    /** One pack after another; a pack that fails doesn't stop the rest. */
    void installTicked() {
        started = true;
        List<Packs.Pack> todo = new ArrayList<>();
        for (int i = 0; i < boxes.size(); i++) if (boxes.get(i).isChecked()) todo.add(offered.get(i));
        for (CheckBox b : boxes) b.setEnabled(false);
        canInstall(false);
        close.setEnabled(false);
        dialog.setCancelable(false);
        bar.setVisibility(View.VISIBLE);
        status.setVisibility(View.VISIBLE);
        new Thread(() -> {
            List<String> failed = new ArrayList<>(), failedIds = new ArrayList<>();
            for (int i = 0; i < todo.size(); i++) {
                Packs.Pack p = todo.get(i);
                String what = "Downloading " + p.name + (todo.size() > 1 ? " (" + (i + 1) + " of " + todo.size() + ")" : "") + "…";
                a.runOnUiThread(() -> { status.setText(what); bar.setProgress(0); });
                try {
                    Packs.install(a.getFilesDir(), a.getCacheDir(), p, (done, total) -> a.runOnUiThread(() -> bar.setProgress((int) (done * 1000 / Math.max(1, total)))));
                } catch (Exception e) {
                    failed.add(p.name + ": " + Packs.why(e));
                    failedIds.add(p.id);
                }
            }
            a.runOnUiThread(() -> finished(todo, failed, failedIds));
        }).start();
    }

    void finished(List<Packs.Pack> todo, List<String> failed, List<String> failedIds) {
        boolean maps = false, games = false; // a region's pictures arrived: the open maps show them
        for (Packs.Pack p : todo) if (!failedIds.contains(p.id)) { maps |= p.region; games |= !p.region; }
        if (maps) Regions.changed(); // the windows alive now, whichever started the download
        if (a.isDestroyed()) return; // this sheet's window was closed or rebuilt while it downloaded: nothing left to update
        bar.setVisibility(View.GONE);
        install.setVisibility(View.GONE); // nothing left to download from this sheet
        close.setEnabled(true);
        close.setText("Done");
        dialog.setCancelable(true);
        int ok = todo.size() - failed.size();
        if (maps && !games && failed.isEmpty()) { dialog.dismiss(); testInstall = null; a.toast("Maps downloaded"); return; } // straight back to them
        status.setText((ok > 0 ? ok + (ok == 1 ? " download" : " downloads") + " finished." + (games ? " Switch games in Options → Game." : "") : "")
                + (failed.isEmpty() ? "" : (ok > 0 ? "\n" : "") + "Couldn't download " + String.join("; ", failed)));
        // a guide that was open when it was updated reopens on its new files
        for (Packs.Pack p : todo) if ((p.id.equals(Base.game.id) || p.id.equals(testInstall)) && !failedIds.contains(p.id)) {
            testInstall = null;
            dialog.dismiss();
            a.switchGame(Game.find(Game.installed(a.getFilesDir()), p.id));
            return;
        }
        if (a instanceof MainActivity) ((MainActivity) a).refreshTab(); // Options lists the new guides
    }

    TextView dim(TextView t) { t.setAlpha(0.6f); return t; }
}
