package local.thor.mmochecklist;

import android.app.AlertDialog;
import android.content.Intent;
import android.database.Cursor;
import android.net.Uri;
import android.provider.OpenableColumns;

import java.io.ByteArrayOutputStream;
import java.io.InputStream;
import java.util.ArrayList;
import java.util.HashMap;
import java.util.List;
import java.util.Map;

/**
 * Ticks from a save file: each guide (and version) can be linked to the save its emulator writes, picked once with
 * Android's file picker. ThorDex reads it again whenever the emulator rewrites it and adds what the save has caught.
 * It never takes ticks away.
 */
final class Saves {
    private Saves() {}

    static final int PICK = 7301; // request code for the file picker

    static String key() { return "save:" + Base.caughtSave(); }
    static String linkedName() { return Base.prefs.getString("saveName:" + Base.caughtSave(), null); }
    static String lastRead() { return Base.prefs.getString("saveRead:" + Base.caughtSave(), null); }

    /** Why the open guide's saves can't be read, or null when they can. */
    static String cant(Dex dex) {
        if (Base.game.builtIn()) return "PokeMMO keeps your progress on its servers.";
        Map<String, Integer> num = new HashMap<>();
        for (Dex.Mon m : dex.all()) num.putIfAbsent(m.name, m.num);
        boolean national = Integer.valueOf(25).equals(num.get("Pikachu"))
                && num.getOrDefault("Bulbasaur", 1) == 1 && num.getOrDefault("Chikorita", 152) == 152 && num.getOrDefault("Treecko", 252) == 252
                && num.getOrDefault("Turtwig", 387) == 387 && num.getOrDefault("Bidoof", 399) == 399;
        if (!national) return Base.game.name + " numbers its Pokémon its own way, so ThorDex can't read its saves yet.";
        if (maxNum(dex) > 52 * 8) return Base.game.name + " has more Pokémon than the original games had room for in their saves, so ThorDex can't read its saves yet.";
        return null;
    }

    static int maxNum(Dex dex) {
        int max = 0;
        for (Dex.Mon m : dex.all()) max = Math.max(max, m.num);
        return max;
    }

    /** The guide's Pokémon for these dex numbers: each number's first entry (its base form). */
    static List<Dex.Mon> mons(Dex dex, int[] nums) {
        Map<Integer, Dex.Mon> first = new HashMap<>();
        for (Dex.Mon m : dex.all()) first.putIfAbsent(m.num, m);
        List<Dex.Mon> out = new ArrayList<>();
        for (int n : nums) if (first.containsKey(n)) out.add(first.get(n));
        return out;
    }

    static void pick(Base a) {
        Intent i = new Intent(Intent.ACTION_OPEN_DOCUMENT).addCategory(Intent.CATEGORY_OPENABLE).setType("*/*");
        a.startActivityForResult(i, PICK);
    }

    static byte[] read(Base a, Uri uri) throws java.io.IOException {
        try (InputStream in = a.getContentResolver().openInputStream(uri)) {
            if (in == null) throw new java.io.IOException("no stream");
            ByteArrayOutputStream out = new ByteArrayOutputStream();
            byte[] buf = new byte[8192];
            for (int n; (n = in.read(buf)) > 0; ) {
                out.write(buf, 0, n);
                if (out.size() > 1 << 20) throw new java.io.IOException("too big for a save"); // GB and GBA saves are at most 128 KB
            }
            return out.toByteArray();
        }
    }

    static String name(Base a, Uri uri) {
        try (Cursor c = a.getContentResolver().query(uri, new String[]{OpenableColumns.DISPLAY_NAME}, null, null, null)) {
            if (c != null && c.moveToFirst() && c.getString(0) != null) return c.getString(0);
        } catch (Exception ignored) {}
        return uri.getLastPathSegment();
    }

    /** The file picker's answer: read the save and, if it has a Pokédex, show what it has caught before linking it. */
    static void picked(Base a, Uri uri) {
        String file = name(a, uri);
        int[] nums;
        try { nums = SaveFile.caught(read(a, uri), maxNum(a.dex())); } catch (Exception e) { nums = null; }
        if (nums == null) {
            new AlertDialog.Builder(a).setTitle("No Pokédex found")
                    .setMessage("ThorDex didn't find a Pokédex in " + file + ".\n\nPick the .sav or .srm file your emulator keeps for "
                            + Base.game.name + ", after saving in the game with at least one Pokémon caught.\n\n"
                            + "Some hacks keep their Pokédex somewhere else in the save. ThorDex can't read those yet.")
                    .setPositiveButton("OK", null).show();
            return;
        }
        List<Dex.Mon> mons = mons(a.dex(), nums);
        List<Integer> add = new ArrayList<>();
        StringBuilder names = new StringBuilder();
        for (int i = 0; i < mons.size(); i++) {
            if (!Base.caught(mons.get(i).id)) add.add(mons.get(i).id);
            if (i < 8) names.append(i == 0 ? "" : ", ").append(mons.get(i).name);
        }
        if (mons.size() > 8) names.append(", and ").append(mons.size() - 8).append(" more");
        String what = add.isEmpty() ? "They're all ticked already." : "ThorDex will add " + add.size() + (add.size() == 1 ? " tick" : " ticks") + ". It never takes ticks away.";
        new AlertDialog.Builder(a).setTitle("Your save has " + mons.size() + " caught")
                .setMessage(names + ".\n\n" + what + "\n\nFrom now on ThorDex reads " + file + " whenever your emulator saves it.")
                .setPositiveButton(add.isEmpty() ? "Link it" : "Add ticks", (d, w) -> {
                    a.getContentResolver().takePersistableUriPermission(uri, Intent.FLAG_GRANT_READ_URI_PERMISSION);
                    Base.prefs.edit().putString(key(), uri.toString()).putString("saveName:" + Base.caughtSave(), file).apply();
                    a.addCaught(add);
                    noteRead(mons.size());
                    if (Base.main != null && Base.main.optionsScreen != null) Base.main.optionsScreen.refresh();
                })
                .setNegativeButton("Wrong file", null).show();
    }

    private static final android.os.Handler LOOP = new android.os.Handler(android.os.Looper.getMainLooper());
    private static long seenModified;
    private static String seenLink;

    /** While ThorDex is on screen, looks at the linked save every 4 seconds and reads it when the emulator rewrote it.
     *  (On the Thor ThorDex stays open beside the game, so it never pauses and resumes while you play.) */
    private static final Runnable WATCH = new Runnable() {
        @Override public void run() {
            Base w = Base.main != null ? Base.main : Base.top;
            if (w == null || Base.shown == 0) return; // started again by the next onStart
            quietly(w, false);
            LOOP.postDelayed(this, 4000);
        }
    };

    static void watch() { LOOP.removeCallbacks(WATCH); LOOP.post(WATCH); }

    /** Reads the linked save (if any) off the main thread, when it changed or always, and adds its new catches with a
     *  toast naming them. */
    static void quietly(Base a, boolean always) {
        String link = Base.prefs.getString(key(), null);
        if (link == null || Base.game.builtIn()) return;
        String of = Base.caughtSave();
        int max = maxNum(a.dex()); // the dex is read on this thread only
        new Thread(() -> {
            Uri uri = Uri.parse(link);
            long modified = modified(a, uri);
            synchronized (Saves.class) {
                if (!always && link.equals(seenLink) && modified == seenModified) return;
                seenLink = link; seenModified = modified;
            }
            int[] nums;
            try { nums = SaveFile.caught(read(a, uri), max); } catch (Exception e) { nums = null; }
            int[] found = nums;
            a.runOnUiThread(() -> {
                if (!of.equals(Base.caughtSave())) return; // the guide changed meanwhile
                if (found == null) { if (always) a.toast("Couldn't read " + linkedName() + ". Choose it again in Options."); return; }
                List<Integer> add = new ArrayList<>();
                StringBuilder names = new StringBuilder();
                for (Dex.Mon m : mons(a.dex(), found))
                    if (!Base.caught(m.id)) { add.add(m.id); names.append(names.length() == 0 ? "" : ", ").append(m.name); }
                noteRead(found.length);
                if (!add.isEmpty()) {
                    a.addCaught(add);
                    a.toast((add.size() == 1 ? "1 new catch" : add.size() + " new catches") + " from your save: " + names);
                } else if (always) a.toast("Nothing new in your save");
                if (Base.main != null && Base.main.optionsScreen != null) Base.main.optionsScreen.refresh();
            });
        }).start();
    }

    /** When the file was last written, as its storage app says; 0 if it doesn't say. */
    static long modified(Base a, Uri uri) {
        try (Cursor c = a.getContentResolver().query(uri, new String[]{android.provider.DocumentsContract.Document.COLUMN_LAST_MODIFIED}, null, null, null)) {
            if (c != null && c.moveToFirst() && !c.isNull(0)) return c.getLong(0);
        } catch (Exception ignored) {}
        return 0;
    }

    static void noteRead(int caught) {
        String when = java.text.DateFormat.getTimeInstance(java.text.DateFormat.SHORT).format(new java.util.Date());
        Base.prefs.edit().putString("saveRead:" + Base.caughtSave(), "Last read " + when + " · " + caught + " caught").apply();
    }

    static void unlink(Base a) {
        String link = Base.prefs.getString(key(), null);
        if (link != null) {
            try { a.getContentResolver().releasePersistableUriPermission(Uri.parse(link), Intent.FLAG_GRANT_READ_URI_PERMISSION); } catch (Exception ignored) {}
        }
        String of = Base.caughtSave();
        Base.prefs.edit().remove(key()).remove("saveName:" + of).remove("saveRead:" + of).apply();
    }
}
