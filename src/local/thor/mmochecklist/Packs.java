package local.thor.mmochecklist;

import org.json.JSONArray;
import org.json.JSONObject;

import java.io.File;
import java.io.FileOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.HttpURLConnection;
import java.net.URL;
import java.security.MessageDigest;
import java.util.ArrayList;
import java.util.List;
import java.util.zip.ZipEntry;
import java.util.zip.ZipInputStream;

/**
 * Downloadable guides. packs.json lists every pack ({"packs": [{"id", "name", "platform", "version", "size", "sha256",
 * "url"}]}); a url may be relative to packs.json, so the packs can move host together with it. A pack is a zip of
 * pack.json, dex.db and its images, unpacked into files/packs/<id>/. packs.json's "regions" lists PokeMMO's map pictures
 * the same way, one pack per region (see Regions), unpacked into files/regions/<id>/; versions before 1.2.3 don't read it.
 * Its "paused" lists guides that are closed to new downloads, with a "why": a copy already installed still gets its
 * updates. Versions before 1.2.3 don't read it either, so they simply don't offer those guides.
 */
public final class Packs {
    // shortcut: the manifest's home is fixed here; move it by publishing a packs.json there that points elsewhere
    static final String FEED = "https://dl.getthordex.com/packs/packs.json";

    public static final class Pack { String id, name, platform, url, sha256, paused; int version; long size; boolean region; }

    /** Said for a paused guide whose entry has no "why" of its own. */
    static final String PAUSED = "New downloads of this guide are paused for now. If you already have it, it keeps working and still gets updates.";

    private Packs() { }

    /** The feed: dl.getthordex.com, or a local test server set with --es packsFeed http://127.0.0.1:PORT/packs.json. */
    static String feed() { return Base.prefs.getString("packsFeed", FEED); }

    static List<Pack> list(String feed) throws Exception {
        HttpURLConnection c = open(feed);
        if (c.getResponseCode() == 404) return new ArrayList<>(); // nothing published yet
        if (c.getResponseCode() != 200) throw new IOException("the guide list answered " + c.getResponseCode());
        JSONObject all = new JSONObject(Updater.read(c.getInputStream()));
        List<Pack> out = new ArrayList<>();
        JSONArray regions = all.optJSONArray("regions"), a = all.getJSONArray("packs");
        for (int i = 0; regions != null && i < regions.length(); i++) {
            Pack p = parse(feed, regions.getJSONObject(i));
            p.region = true;
            if (p.id.matches("mmo-[a-z0-9-]+")) out.add(p);
        }
        for (int i = 0; i < a.length(); i++) {
            Pack p = parse(feed, a.getJSONObject(i));
            if (p.id.matches("[a-z0-9-]+") && !p.id.equals(Game.BUILT_IN)) out.add(p);
        }
        JSONArray paused = all.optJSONArray("paused");
        List<String> ids = new ArrayList<>();
        for (int i = 0; paused != null && i < paused.length(); i++) {
            JSONObject j = paused.getJSONObject(i);
            Pack p = parse(feed, j);
            boolean listed = false; // also in "packs" (publish_packs.sh refuses that): downloadable wins
            for (Pack q : out) listed |= q.id.equals(p.id);
            if (listed || !p.id.matches("[a-z0-9-]+") || p.id.equals(Game.BUILT_IN)) continue;
            p.paused = j.optString("why", "").isEmpty() ? PAUSED : j.getString("why");
            out.add(p);
            ids.add(p.id);
        }
        Base.prefs.edit().putString("pausedIds", String.join(",", ids)).apply(); // for Remove a guide's warning, offline too
        return out;
    }

    private static Pack parse(String feed, JSONObject j) throws Exception {
        Pack p = new Pack();
        p.id = j.getString("id"); p.name = j.getString("name"); p.platform = j.optString("platform", "");
        p.version = j.getInt("version"); p.size = j.getLong("size"); p.sha256 = j.getString("sha256");
        p.url = new URL(new URL(feed), j.getString("url")).toString();
        return p;
    }

    /** A guide's row in Add a guide: "paused" (greyed, not downloadable), "" (to download), "update available" or "downloaded". */
    public static String state(boolean paused, boolean installed, int have, int version) {
        return !installed ? (paused ? "paused" : "") : have < version ? "update available" : "downloaded";
    }

    /** Was this guide paused for new downloads, when the feed was last read? */
    static boolean paused(String id) {
        return java.util.Arrays.asList(Base.prefs.getString("pausedIds", "").split(",")).contains(id);
    }

    /** The feed's ids (in its order) whose installed copy is older: id -> version, installed and offered. */
    public static List<String> updates(java.util.Map<String, Integer> installed, java.util.Map<String, Integer> offered) {
        List<String> out = new ArrayList<>();
        for (java.util.Map.Entry<String, Integer> e : offered.entrySet()) {
            Integer have = installed.get(e.getKey());
            if (have != null && have < e.getValue()) out.add(e.getKey());
        }
        return out;
    }

    interface Progress { void at(long done, long total); }

    private static final java.util.Set<String> placed = new java.util.HashSet<>(); // id and sha256 of each pack put in place this run

    /**
     * Downloads, checks and unpacks one pack, then puts it in place of any older copy. One at a time: two windows can ask
     * for the same guide at once, and they would share its files. The second then finds it in place and returns.
     */
    static synchronized void install(File filesDir, File cacheDir, Pack p, Progress progress) throws Exception {
        File zip = new File(cacheDir, "pack-" + p.id + ".zip");
        File packs = new File(filesDir, p.region ? "regions" : "packs"), tmp = new File(packs, ".new-" + p.id), dest = new File(packs, p.id);
        if (placed.contains(p.id + " " + p.sha256) && new File(dest, "pack.json").isFile()) return;
        try {
            download(p, zip, progress);
            delete(tmp);
            unzip(zip, tmp);
            String meta = Updater.read(new java.io.FileInputStream(new File(tmp, "pack.json")));
            if (p.region) { // pictures only: the data is built in
                if (!new JSONObject(meta).getString("id").equals(p.id)) throw new IOException("the download is a different guide");
            } else {
                Game g = Game.parse(meta, dest);
                if (!g.id.equals(p.id)) throw new IOException("the download is a different guide");
                if (!new File(tmp, "dex.db").isFile()) throw new IOException("the guide has no data");
            }
            delete(dest); // an open game keeps reading its old files until it is reopened
            if (!tmp.renameTo(dest)) throw new IOException("couldn't put the guide in place");
            placed.add(p.id + " " + p.sha256);
        } finally {
            zip.delete();
            delete(tmp); // a failed install's half (storage full, a damaged file): nothing after a good rename
        }
    }

    /**
     * What went wrong, for the person reading it: "no connection" offline, "the connection was cut off" when it dropped
     * (Android's raw words name its internals), else the error's own words, else its kind.
     */
    public static String why(Exception e) {
        for (Throwable t = e; t != null; t = t.getCause()) {
            if (t instanceof java.net.UnknownHostException || t instanceof java.net.ConnectException
                    || t instanceof java.net.NoRouteToHostException || t instanceof java.net.SocketTimeoutException) return "no connection";
            if (t instanceof java.io.EOFException || t instanceof java.net.SocketException
                    || String.valueOf(t.getMessage()).startsWith("unexpected end of stream")) return "the connection was cut off";
        }
        return e.getMessage() != null ? e.getMessage() : e.getClass().getSimpleName();
    }

    static void download(Pack p, File to, Progress progress) throws Exception {
        HttpURLConnection c = open(p.url); // a redirect from https to https is followed
        if (c.getResponseCode() != 200) throw new IOException("download answered " + c.getResponseCode());
        MessageDigest sha = MessageDigest.getInstance("SHA-256");
        long got = 0;
        try (InputStream in = c.getInputStream(); OutputStream out = new FileOutputStream(to)) {
            byte[] buf = new byte[65536];
            int n;
            while ((n = in.read(buf)) > 0) {
                out.write(buf, 0, n);
                sha.update(buf, 0, n);
                got += n;
                if (got > p.size) throw new IOException("the download is bigger than listed");
                progress.at(got, p.size);
            }
        }
        if (got != p.size) throw new IOException("download stopped early");
        if (!hex(sha.digest()).equalsIgnoreCase(p.sha256)) throw new IOException("the download is damaged");
    }

    static void unzip(File zip, File into) throws IOException {
        try (ZipInputStream in = new ZipInputStream(new java.io.FileInputStream(zip))) {
            byte[] buf = new byte[65536];
            for (ZipEntry e; (e = in.getNextEntry()) != null; ) {
                File f = inside(into, e.getName());
                if (e.isDirectory()) { f.mkdirs(); continue; }
                f.getParentFile().mkdirs();
                try (OutputStream out = new FileOutputStream(f)) {
                    int n;
                    while ((n = in.read(buf)) > 0) out.write(buf, 0, n);
                }
            }
        }
    }

    /** The file a zip entry names, refusing names that would land outside the pack's folder ("../", absolute paths). */
    public static File inside(File dir, String name) throws IOException {
        File f = new File(dir, name).getCanonicalFile();
        if (!f.getPath().startsWith(dir.getCanonicalPath() + File.separator)) throw new IOException("bad file name in the guide: " + name);
        return f;
    }

    public static String hex(byte[] b) {
        StringBuilder s = new StringBuilder();
        for (byte x : b) s.append(String.format("%02x", x));
        return s.toString();
    }

    /** "4.2 MB" */
    public static String size(long bytes) {
        return bytes < 1_000_000 ? Math.max(1, bytes / 1000) + " kB" : String.format(java.util.Locale.US, "%.1f MB", bytes / 1e6);
    }

    static void delete(File f) {
        File[] kids = f.listFiles();
        if (kids != null) for (File k : kids) delete(k);
        f.delete();
    }

    private static HttpURLConnection open(String url) throws IOException {
        HttpURLConnection c = (HttpURLConnection) new URL(url).openConnection();
        c.setConnectTimeout(10000);
        c.setReadTimeout(30000);
        c.setRequestProperty("User-Agent", "ThorDex-packs");
        return c;
    }
}
