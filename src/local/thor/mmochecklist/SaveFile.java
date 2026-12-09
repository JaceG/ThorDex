package local.thor.mmochecklist;

import java.util.ArrayList;
import java.util.List;

/**
 * The Pokédex in a GB, GBC or GBA save file: the dex numbers it marks as caught. A Pokédex is two bit arrays side by
 * side, caught then seen, and every caught Pokémon is also seen. Only the original games' places are read
 * (Red/Blue/Yellow, Gold/Silver, Crystal, Ruby to Emerald and FireRed/LeafGreen), so hacks that keep them work.
 * shortcut: hacks that moved or grew the Pokédex aren't read; searching saves for the pair found false matches.
 */
public final class SaveFile {
    private SaveFile() {}

    /** Dex numbers caught, in order, or null when no Pokédex is found. maxNum: the guide's highest dex number. */
    public static int[] caught(byte[] d, int maxNum) {
        if (d.length >= 0x1C000) { // a GBA save: 2 slots of 14 sections of 4 KB
            byte[] sb2 = saveBlock2(d);
            return sb2 == null || maxNum > 52 * 8 ? null : pokedex(sb2, 0x28, 52, maxNum);
        }
        if (d.length < 0x8000) return null;
        if (maxNum <= 151) return pokedex(d, 0x25A3, 19, maxNum); // Red/Blue/Yellow
        int[] crystal = pokedex(d, 0x2A27, 32, maxNum);
        return crystal != null ? crystal : pokedex(d, 0x2A4C, 32, maxNum); // else Gold/Silver
    }

    /** The newest valid slot's SaveBlock2 (section 0, which holds the Pokédex), or null when no slot is valid. */
    static byte[] saveBlock2(byte[] d) {
        int bestSlot = -1;
        long bestIndex = -1;
        for (int slot = 0; slot < 2; slot++)
            for (int s = 0; s < 14; s++) {
                int o = (slot * 14 + s) * 0x1000;
                if (o + 0x1000 > d.length || u32(d, o + 0xFF8) != 0x08012025L) continue;
                if (u32(d, o + 0xFFC) > bestIndex) { bestIndex = u32(d, o + 0xFFC); bestSlot = slot; }
            }
        for (int s = 0; bestSlot >= 0 && s < 14; s++) {
            int o = (bestSlot * 14 + s) * 0x1000;
            if (u32(d, o + 0xFF8) == 0x08012025L && d[o + 0xFF4] == 0 && d[o + 0xFF5] == 0)
                return java.util.Arrays.copyOfRange(d, o, o + 0xF80);
        }
        return null;
    }

    /**
     * The caught dex numbers at o: len bytes caught, then len bytes seen. Null unless every caught one is seen, at
     * least one is caught, not every bit is set and nothing is seen past maxNum.
     */
    static int[] pokedex(byte[] b, int o, int len, int maxNum) {
        if (o + 2 * len > b.length) return null;
        List<Integer> got = new ArrayList<>();
        for (int i = 0; i < len * 8; i++) {
            boolean caught = (b[o + i / 8] >> (i % 8) & 1) != 0, seen = (b[o + len + i / 8] >> (i % 8) & 1) != 0;
            if (caught && !seen || seen && i >= maxNum) return null;
            if (caught) got.add(i + 1);
        }
        if (got.isEmpty() || got.size() == len * 8) return null; // all set: unwritten flash (0xFF), not a full Pokédex
        int[] out = new int[got.size()];
        for (int i = 0; i < out.length; i++) out[i] = got.get(i);
        return out;
    }

    static long u32(byte[] d, int o) {
        return (d[o] & 0xFFL) | (d[o + 1] & 0xFFL) << 8 | (d[o + 2] & 0xFFL) << 16 | (d[o + 3] & 0xFFL) << 24;
    }
}
