package local.thor.mmochecklist;

import java.util.ArrayList;
import java.util.List;
import java.util.Set;

/**
 * Catch odds for the guides' games, each worked out the way its game's code does (pret's disassemblies, Polished
 * Crystal's and the hacks' own sources, pokeemerald-expansion). Like PokeMMO's, they count the Pokémon's base HP
 * stat as its full health, so "1 HP" means 1 out of that number.
 */
public final class Catch {
    /** The kinds of catch maths. Yellow Legacy's is Gen 1's with every ball using the same HP factor (see engine()). */
    public static final int GEN1 = 1, YELLOW_LEGACY = 2, GEN2 = 3, POLISHED = 4, GEN3 = 5, EXPANSION = 6;
    public static final int POKE = 0, GREAT = 1, ULTRA = 2, QUICK = 3, DUSK = 4, NET = 5, REPEAT = 6;
    static final String[] BALLS = {"Poké Ball", "Great Ball", "Ultra Ball", "Quick Ball", "Dusk Ball", "Net Ball", "Repeat Ball"};
    static final String[] WHEN = {"", "", "", "first turn", "night or cave", "", "caught before"};
    /** Each kind's bonus for each ball as {numerator, denominator}, or null where its games have no such ball. */
    static final int[][][] BONUS = new int[7][][];
    static {
        BONUS[GEN2] = new int[][]{{1, 1}, {3, 2}, {2, 1}, null, null, null, null};
        BONUS[POLISHED] = new int[][]{{1, 1}, {3, 2}, {2, 1}, {5, 1}, {3, 1}, {7, 2}, {7, 2}};
        BONUS[GEN3] = new int[][]{{10, 10}, {15, 10}, {20, 10}, null, null, {30, 10}, {30, 10}};
        BONUS[EXPANSION] = new int[][]{{100, 100}, {150, 100}, {200, 100}, {500, 100}, {300, 100}, {350, 100}, {350, 100}};
    }
    static final String[] NOTE = {"",
            "Red, Blue and Yellow's code does.",
            "Yellow Legacy's code does, where every ball weighs HP alike.",
            "Gold, Silver and Crystal's code does.",
            "Polished Crystal's code does, leaving out critical captures.",
            "FireRed and Emerald's code does.",
            "pokeemerald-expansion's code does, leaving out critical captures and its bonus below level 14."};

    /** Which maths a guide's game uses, by pack id. */
    // shortcut: a list of the packs there are, every other one counted as a FireRed or Emerald hack; a pack built on
    // another game needs its id added here
    public static int engine(String id) {
        switch (id) {
            case "yellow-rediscovered": return GEN1;
            case "yellow-legacy": return YELLOW_LEGACY;
            case "crystal-legacy": case "mystic-crystal": case "silver-mirror": return GEN2;
            case "polished-crystal": case "crystal-inheritance": case "lavender": return POLISHED;
            case "brisk-emerald": case "ceruleum": case "crestfall": case "emerald-adventure": case "rowe": return EXPANSION;
            default: return GEN3;
        }
    }

    /** The balls to list for one Pokémon: Poké, Great and Ultra, then the game's others whose bonus a table can show. */
    static List<Integer> balls(int engine, Dex.Mon m, Set<String> items) {
        List<Integer> out = new ArrayList<>();
        for (int b = 0; b < BALLS.length; b++) {
            boolean has = b <= ULTRA || BONUS[engine] != null && BONUS[engine][b] != null && items.contains(BALLS[b]);
            if (b == NET) has &= "Water".equals(m.type1) || "Water".equals(m.type2) || "Bug".equals(m.type1) || "Bug".equals(m.type2);
            if (has) out.add(b);
        }
        return out;
    }

    static String label(int ball) { return BALLS[ball] + (WHEN[ball].isEmpty() ? "" : ", " + WHEN[ball]); }

    /** The chance in percent, to one decimal place, that one throw catches the Pokémon. */
    public static double chance(int engine, int ball, int catchRate, int baseHp, boolean fullHp, boolean asleep) {
        double p = probability(engine, ball, catchRate, Math.max(1, baseHp), fullHp ? Math.max(1, baseHp) : 1, asleep);
        return Math.round(Math.min(1, p) * 1000) / 10.0;
    }

    static double probability(int engine, int ball, int rate, int maxHp, int hp, boolean asleep) {
        switch (engine) {
            case GEN1: case YELLOW_LEGACY: {
                // a first random number in 0..n: below the status value catches; above it by more than the catch rate
                // fails; otherwise a second number 0..255 must not pass w
                int n = ball == POKE ? 255 : ball == GREAT ? 200 : 150, status = asleep ? 25 : 0;
                int factor = engine == YELLOW_LEGACY ? 4 : ball == GREAT ? 8 : 12;
                int w = maxHp * 255 / factor / Math.max(hp / 4, 1);
                int through = Math.max(0, Math.min(rate, n - status) + 1);
                return (status + through * (w > 255 ? 1 : (w + 1) / 256.0)) / (n + 1);
            }
            case GEN2: {
                int r = Math.min(255, rate * BONUS[GEN2][ball][0] / BONUS[GEN2][ball][1]);
                int m3 = 3 * maxHp, h2 = 2 * hp;
                if (m3 > 255) { m3 /= 4; h2 = Math.max(1, h2 / 4); } // the game's maths is one byte wide
                int x = Math.max(1, r * (m3 - h2) / m3);
                x = Math.min(255, x + (asleep ? 10 : 0));
                return (x + 1) / 256.0; // caught when a random 0..255 is at most x
            }
            case POLISHED: {
                long v = (3L * maxHp - 2L * hp) * BONUS[POLISHED][ball][0] / BONUS[POLISHED][ball][1] * rate;
                if (asleep && v <= 0xFFFFFF) v = v * 5 / 2;
                long a = v > 0xFFFFFF ? 255 : Math.max(1, Math.min(255, v / 3 / maxHp));
                if (a >= 255) return 1;
                int shake = (int) (256 * Math.pow(a / 255.0, 0.1875)); // its table: 256 / (255 / a) ^ 0.1875
                return Math.pow(shake / 256.0, 4); // four wobble checks, each a random 0..255 below it
            }
            default: { // GEN3, EXPANSION
                int[] bonus = BONUS[engine][ball];
                long odds;
                if (engine == GEN3) {
                    odds = (long) (rate * bonus[0] / bonus[1]) * (3 * maxHp - 2 * hp) / (3 * maxHp);
                    if (asleep) odds *= 2;
                } else {
                    odds = (3L * maxHp - 2 * hp) * rate / (3 * maxHp) * bonus[0] / bonus[1];
                    if (asleep) odds = odds * 25 / 10;
                }
                if (odds <= 0) return 0;
                if (odds > 254) return 1;
                long shake = 1048560 / isqrt(isqrt(16711680 / odds));
                return Math.pow(Math.min(1, shake / 65536.0), 4); // four shake checks, each a random 0..65535 below it
            }
        }
    }

    static long isqrt(long x) {
        long r = (long) Math.sqrt(x);
        while (r * r > x) r--;
        while ((r + 1) * (r + 1) <= x) r++;
        return r;
    }
}
