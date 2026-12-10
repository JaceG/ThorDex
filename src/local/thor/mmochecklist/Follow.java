package local.thor.mmochecklist;

import android.os.Handler;
import android.os.Looper;

import java.net.DatagramPacket;
import java.net.DatagramSocket;
import java.net.InetAddress;
import java.net.SocketTimeoutException;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.List;
import java.util.Map;

/**
 * Follow: where you are in a game running in RetroArch, read from the game's memory over RetroArch's network commands
 * (UDP 127.0.0.1:55355, READ_CORE_MEMORY). Android's RetroArch answers from Nightly 1.22.2 on; stable never opens the
 * port (measured on the Thor, 2026-12-08). It answers about once a frame, and only while its window isn't covered.
 *
 * The guide's Atlas says which maps the game has and how big each is, so every address is checked against it: the map
 * must be one of the guide's and your spot must be on it.
 * - Game Boy Advance: SaveBlock1 starts with your spot (x, y) and your map (group, number), then four more map
 *   references (where Continue, a warp, the last Pokémon Center and Escape Rope lead). FireRed and Emerald keep a
 *   pointer to it at a fixed address, Ruby keeps it at one; a hack compiled anew moves the pointer, so IWRAM is searched
 *   for a pointer to a block that passes the same check. A guide can name the pointer (pack.json "followAt").
 * - Game Boy Color (pokecrystal's engine): map group, map number, y, x in a row in WRAM. Game Boy (pokered's): map,
 *   then y and x three and four bytes on. The guide's own address (pack.json "followAt") or else Crystal's and Yellow's
 *   is taken once it moves a step as you walk; with neither, any place that fits and walks five spots a step at a time.
 *   Even a known address waits for that step: other WRAM there can hold numbers that fit some map.
 */
public final class Follow implements Runnable {
    public interface Listener {
        /** You are on this map ("group.number", or "number" on Game Boy) at this spot, in 16-px steps. */
        void at(String map, int x, int y);
        /** The game's flags (the item finder: hidden items picked up), read now and then while following. */
        void flags(byte[] flags);
        void state(int state);
        /** The guide's extra blocks of memory (Emerald Rogue's run), read now and then while following. */
        default void extra(byte[][] blocks) {}
    }

    static final int NO_ANSWER = 1, NO_GAME = 2, LOOKING = 3, WALK = 4, FOLLOWING = 5;

    // FireRed and LeafGreen, Emerald: gSaveBlock1Ptr (pret's pokefirered.sym, pokeemerald.sym)
    static final int[] GBA_POINTERS = {0x03005008, 0x03005D8C};
    static final int RUBY_SAVE = 0x02025734; // Ruby and Sapphire: gSaveBlock1 itself (pokeruby.sym)
    // wMapGroup: Crystal and Prism, Gold and Silver, Lavender, Orange (their .sym files)
    static final int[] GBC_MAPS = {0xDCB5, 0xDA00, 0xDCA3, 0xDBA2};
    static final int[] GB_MAPS = {0xD35D, 0xD35E}; // wCurMap: Yellow, Red and Blue

    final Map<String, int[]> maps; // the guide's map numbers -> width and height in steps
    final boolean oneNumber; // Game Boy: maps have a number but no group
    final Listener out;
    Handler main; // made on the reading thread's start: the Mac's self-check has no Android main thread
    volatile boolean running = true, visible = true;

    DatagramSocket sock;
    boolean answered;
    int machine; // 0 unknown, 1 Game Boy Advance, 2 Game Boy (Color)
    int pointer, block, gb; // where it found you: a pointer to SaveBlock1, SaveBlock1 itself, or the Game Boy map byte
    List<Spot> watch; // Game Boy places that fit, while it waits for one to move as you walk
    int misses, lastState;
    String last;

    final int at; // the guide's own address (Game.followAt): a Game Boy game's map byte, a GBA game's SaveBlock1 pointer; 0 if none
    final int flagsAt; // the item finder: SaveBlock1's flags' offset (GBA), or the flags' address (GB); 0 for none
    volatile boolean wantFlags; // read them only while the item finder is on
    volatile int[] extra; // {address, length...} of blocks to read beside your spot (RogueRun.blocks()), or null
    int extraPolls;
    int polls;

    public Follow(Map<String, int[]> maps, int at, int flagsAt, Listener out) {
        this.maps = maps;
        this.at = at;
        this.flagsAt = flagsAt;
        this.out = out;
        boolean one = true;
        for (String k : maps.keySet()) if (k.contains(".")) one = false;
        oneNumber = one;
    }

    void stop() { running = false; }

    @Override public void run() {
        main = new Handler(Looper.getMainLooper());
        try (DatagramSocket s = new DatagramSocket()) {
            sock = s;
            s.setSoTimeout(400);
            s.connect(InetAddress.getByName("127.0.0.1"), 55355);
            while (running) {
                int state = visible ? step() : lastState;
                if (state != lastState) { lastState = state; int st = state; main.post(() -> { if (running) out.state(st); }); }
                Thread.sleep(state == FOLLOWING || state == WALK ? 200 : 1000);
            }
        } catch (Exception e) {
            android.util.Log.w("ThorDex", "Follow stopped", e);
        }
    }

    int step() {
        answered = false;
        if (machine == 0) {
            if (read(0x080000A0, 12) != null) machine = 1;
            else if (read(0xC000, 1) != null) machine = 2;
            else return answered ? NO_GAME : NO_ANSWER;
        }
        int state = machine == 1 ? gba() : gb();
        if (state == LOOKING && !answered) { forget(); return NO_ANSWER; }
        return state;
    }

    void forget() { machine = pointer = block = gb = 0; watch = null; misses = 0; }

    // ---------- Game Boy Advance ----------

    int gba() {
        if (pointer == 0 && block == 0 && at != 0) {
            // the guide's own pointer (Emerald Rogue's): a run points every other map reference at its hub, which the
            // Atlas leaves out, so your map and spot alone must fit
            int sb = u32(read(at, 4), 0);
            if (!ewram(sb) || saveBlock(read(sb, 44), 0) < 1) return LOOKING;
            pointer = at;
        }
        if (pointer == 0 && block == 0) {
            for (int p : GBA_POINTERS) {
                int sb = u32(read(p, 4), 0);
                if (ewram(sb) && saveBlock(read(sb, 44), 0) >= 2) { pointer = p; break; }
            }
            if (pointer == 0 && saveBlock(read(RUBY_SAVE, 44), 0) >= 2) block = RUBY_SAVE;
            if (pointer == 0 && block == 0) pointer = searchPointer();
            if (pointer == 0 && block == 0) return LOOKING;
        }
        int sb = pointer != 0 ? u32(read(pointer, 4), 0) : block;
        byte[] b = ewram(sb) ? read(sb, 6) : null;
        if (b == null || !fits(key(b[4], b[5]), s16(b, 0), s16(b, 2))) return missed();
        readFlags(sb + flagsAt);
        readExtra();
        return found(key(b[4], b[5]), s16(b, 0), s16(b, 2));
    }

    /** IWRAM's pointer to a SaveBlock1, read whole (about 70 reads, a second or two). 0 if none passes. */
    int searchPointer() {
        byte[] iw = readAll(0x03000000, 0x8000), ew = readAll(0x02000000, 0x40000);
        if (iw == null || ew == null) return 0;
        int best = 0, bestScore = 2;
        for (int i = 0; i + 4 <= iw.length; i += 4) {
            int v = u32(iw, i);
            if (!ewram(v) || v + 44 > 0x02040000) continue;
            int score = saveBlock(ew, v - 0x02000000);
            // pret's engines keep gSaveBlock1Ptr, gSaveBlock2Ptr and gPokemonStoragePtr side by side: a new game has
            // few map references set yet (Recharged Yellow's first room scored 2), so that counts too
            if (score > 0 && i + 12 <= iw.length && ewram(u32(iw, i + 4)) && ewram(u32(iw, i + 8))) score++;
            if (score > bestScore) { bestScore = score; best = 0x03000000 + i; }
        }
        return best;
    }

    /** How sure it is that SaveBlock1 starts here: 0 if not, else 1 for your map and spot plus 1 for each map reference
     *  that is one of the guide's maps with its spot on it. Another one neither counts nor fails: unset (-1), or a map
     *  the guide's Atlas leaves out (Emerald's save on Brisk Emerald's Atlas, 2026-12-09). */
    public int saveBlock(byte[] b, int o) {
        if (b == null || o + 44 > b.length || !fits(key(b[o + 4], b[o + 5]), s16(b, o), s16(b, o + 2))) return 0;
        int zeros = 0;
        for (int i = o; i < o + 44; i++) if (b[i] == 0) zeros++;
        if (zeros > 36) return 0; // cleared memory reads as map 0.0, spot 0,0 everywhere: a real SaveBlock1 has warps' spots in it
        int score = 1;
        for (int w = o + 12; w <= o + 36; w += 8) {
            // a map reference: group, number, warp, padding, then a spot (x, y) on that map, or -1, -1 (go by the warp)
            String k = key(b[w], b[w + 1]);
            if (!maps.containsKey(k)) continue;
            int x = s16(b, w + 4), y = s16(b, w + 6);
            if (x == -1 && y == -1 || fits(k, x, y)) score++;
            else return 0; // a guide's map with a spot off it: not a SaveBlock1
        }
        return score;
    }

    static boolean ewram(int a) { return a >= 0x02000000 && a < 0x02040000; }

    // ---------- Game Boy and Game Boy Color ----------

    int gb() {
        if (gb == 0 && watch == null) {
            // even a known address waits for a step: another hack's WRAM there can hold numbers that fit some map
            // (Polished Crystal's put you in an Ecruteak house while you stood in your room, 2026-12-09)
            byte[] w = readAll(0xC000, 0x2000);
            if (w == null) return LOOKING;
            watch = new ArrayList<>();
            for (int o = 0; o + 5 <= w.length; o++) {
                if (!fitsGb(w, o)) continue;
                boolean known = at != 0 ? o == at - 0xC000 : false;
                if (at == 0) for (int a : oneNumber ? GB_MAPS : GBC_MAPS) known |= o == a - 0xC000;
                // with the guide's own address, that one only: elsewhere in WRAM a sprite's spot can creep along like
                // a walk (Yellow Rediscovered showed Pallet Town while you stood in your room, 2026-12-09)
                if (known || at == 0) watch.add(new Spot(o, gbKey(w, o), gbX(w, o), gbY(w, o), known));
            }
            return watch.isEmpty() ? LOOKING : WALK;
        }
        if (watch != null) return walk();
        byte[] b = read(gb, 5);
        if (b == null || !fitsGb(b, 0)) return missed();
        readFlags(flagsAt);
        return found(gbKey(b, 0), gbX(b, 0), gbY(b, 0));
    }

    /** A place in WRAM that might be you, and the spots it has shown on its map. */
    static final class Spot {
        final int o;
        final boolean known;
        String map;
        int x, y, spots = 1;
        final int[] seen = new int[5];
        Spot(int o, String map, int x, int y, boolean known) { this.o = o; this.map = map; this.x = x; this.y = y; this.known = known; seen[0] = x << 8 | y; }

        /** False if it jumped like a counter; you move a step at a time (two between reads at a run). */
        boolean moveTo(String m, int nx, int ny) {
            if (!m.equals(map)) { map = m; spots = 1; seen[0] = nx << 8 | ny; x = nx; y = ny; return true; } // a door or warp
            if (Math.abs(nx - x) + Math.abs(ny - y) > 2) return false;
            x = nx;
            y = ny;
            int at = nx << 8 | ny;
            for (int i = 0; i < spots; i++) if (seen[i] == at) return true;
            if (spots < seen.length) seen[spots++] = at;
            return true;
        }

        /** You, once it has shown five spots (a value flipping between two, or creeping, isn't sure); a known address, two. */
        boolean walked() { return spots >= (known ? 2 : seen.length); }
    }

    /** Every place that fits, until one moves like you walking. */
    int walk() {
        byte[] w = readAll(0xC000, 0x2000);
        if (w == null) return missed();
        List<Spot> keep = new ArrayList<>();
        Spot won = null;
        for (Spot c : watch) {
            if (!fitsGb(w, c.o)) continue; // shortcut: a place in a WRAM bank that was switched out this read is dropped too
            if (!c.moveTo(gbKey(w, c.o), gbX(w, c.o), gbY(w, c.o))) continue;
            keep.add(c);
            if (c.walked() && (won == null || c.known && !won.known)) won = c;
        }
        boolean knownAlive = false;
        for (Spot c : keep) knownAlive |= c.known;
        if (won != null && !won.known && knownAlive) won = null; // a known address still in the running goes first
        watch = keep;
        if (won != null) { gb = 0xC000 + won.o; watch = null; return found(won.map, won.x, won.y); }
        if (keep.isEmpty()) { watch = null; return LOOKING; }
        return WALK;
    }

    /** Cleared memory (the title screen) reads as the first map at 0,0, so a spot in a map's top-left corner doesn't count. */
    public boolean fitsGb(byte[] b, int o) { return o + 5 <= b.length && (gbX(b, o) | gbY(b, o)) != 0 && fits(gbKey(b, o), gbX(b, o), gbY(b, o)); }
    String gbKey(byte[] b, int o) { return oneNumber ? String.valueOf(b[o] & 255) : key(b[o], b[o + 1]); }
    int gbY(byte[] b, int o) { return b[o + (oneNumber ? 3 : 2)] & 255; }
    int gbX(byte[] b, int o) { return b[o + (oneNumber ? 4 : 3)] & 255; }

    // ---------- shared ----------

    /** Every fifth poll (about a second), while the item finder is on: the flags, enough for every hidden item's. */
    void readFlags(int address) {
        if (!wantFlags || flagsAt == 0 || polls++ % 5 != 0) return;
        byte[] f = read(address, 0x200);
        if (f != null) main.post(() -> { if (running) out.flags(f); });
    }

    void readExtra() {
        int[] e = extra;
        if (e == null || extraPolls++ % 5 != 0) return;
        byte[][] blocks = new byte[e.length / 2][];
        for (int i = 0; i + 1 < e.length; i += 2) if ((blocks[i / 2] = readAll(e[i], e[i + 1])) == null) return;
        main.post(() -> { if (running) out.extra(blocks); });
    }

    static String key(byte group, byte number) { return (group & 255) + "." + (number & 255); }

    boolean fits(String map, int x, int y) {
        int[] d = maps.get(map);
        return d != null && x >= 0 && y >= 0 && x < d[0] && y < d[1];
    }

    int found(String map, int x, int y) {
        misses = 0;
        String now = map + " " + x + " " + y;
        if (!now.equals(last)) { last = now; main.post(() -> { if (running) out.at(map, x, y); }); }
        return FOLLOWING;
    }

    /** A read that didn't fit: a warp or a menu mid-change, or a new game. Ten in a row (two seconds) and it looks again. */
    int missed() {
        if (++misses >= 10) { forget(); return LOOKING; }
        return lastState == WALK ? WALK : FOLLOWING;
    }

    /** One READ_CORE_MEMORY: the bytes, or null (no answer, or nothing at that address). */
    byte[] read(int address, int n) {
        try {
            byte[] cmd = ("READ_CORE_MEMORY " + Integer.toHexString(address) + " " + n).getBytes(StandardCharsets.US_ASCII);
            sock.send(new DatagramPacket(cmd, cmd.length));
            byte[] buf = new byte[65536];
            DatagramPacket in = new DatagramPacket(buf, buf.length);
            while (true) {
                sock.receive(in);
                String r = new String(buf, 0, in.getLength(), StandardCharsets.US_ASCII).trim();
                String[] p = r.split(" ");
                // a late answer to an earlier read (after a timeout) carries another address: skip it
                if (p.length < 3 || !p[0].equals("READ_CORE_MEMORY") || Integer.parseUnsignedInt(p[1], 16) != address) continue;
                answered = true;
                if (p[2].equals("-1")) return null;
                byte[] out = new byte[p.length - 2];
                for (int i = 0; i < out.length; i++) out[i] = (byte) Integer.parseInt(p[i + 2], 16);
                return out;
            }
        } catch (SocketTimeoutException e) {
            return null;
        } catch (Exception e) {
            return null;
        }
    }

    /** A whole region in 4 KB reads (RetroArch serves up to 16 KB in one; older builds may serve less). */
    byte[] readAll(int address, int n) {
        byte[] all = new byte[n];
        for (int at = 0; at < n; ) {
            byte[] b = read(address + at, Math.min(4096, n - at));
            if (b == null || b.length == 0) return null;
            System.arraycopy(b, 0, all, at, Math.min(b.length, n - at));
            at += b.length;
        }
        return all;
    }

    static int u32(byte[] b, int o) {
        return b == null || o + 4 > b.length ? 0 : (b[o] & 255) | (b[o + 1] & 255) << 8 | (b[o + 2] & 255) << 16 | (b[o + 3] & 255) << 24;
    }

    static int s16(byte[] b, int o) { return (short) ((b[o] & 255) | (b[o + 1] & 255) << 8); }
}
