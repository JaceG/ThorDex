import local.thor.mmochecklist.AtlasScreen;
import local.thor.mmochecklist.Catch;
import local.thor.mmochecklist.Dex;
import local.thor.mmochecklist.Filters;
import local.thor.mmochecklist.Follow;
import local.thor.mmochecklist.ItemFinder;
import local.thor.mmochecklist.MainActivity;
import local.thor.mmochecklist.MonGroups;
import local.thor.mmochecklist.Packs;
import local.thor.mmochecklist.Regions;
import local.thor.mmochecklist.SaveFile;
import local.thor.mmochecklist.Stats;
import local.thor.mmochecklist.Updater;
import local.thor.mmochecklist.WhatsNew;
import local.thor.mmochecklist.WildScreen;

import java.util.Arrays;
import java.util.HashSet;
import java.util.List;
import java.util.Set;

/** Run by build.sh on the Mac; exits non-zero if the checklist's text/jump logic, the catch-rate maths, the filters or the game clock break. */
public class SelfCheck {
    static void check(boolean ok, String what) { if (!ok) throw new AssertionError(what); }

    public static void main(String[] a) throws Exception {
        check(MainActivity.tidy("Go north.Talk to Elm.").equals("• Go north\n• Talk to Elm"), "splits sentences");
        check(MainActivity.tidy("Board the S.S. ANNE").equals("• Board the S.S. ANNE"), "keeps S.S. ANNE whole");
        check(MainActivity.tidy("trade your abra for a mr.mime by talking").contains("mr.mime"), "keeps mr.mime whole");
        check(MainActivity.tidy("Get the Exp. Share.Go north to Mt. Ember.").equals("• Get the Exp. Share\n• Go north to Mt. Ember"), "keeps Exp. Share and Mt. Ember whole");

        List<MainActivity.Row> rows = Arrays.asList(
                new MainActivity.Row(true, -1, "PALLET TOWN"),
                new MainActivity.Row(false, 1, "a"),
                new MainActivity.Row(false, 2, "b"),
                new MainActivity.Row(true, -1, "ROUTE 1"),
                new MainActivity.Row(false, 3, "c"));
        Set<Integer> done = new HashSet<>();
        check(MainActivity.firstOpen(rows, done) == 0, "jumps to first heading");
        done.add(1);
        check(MainActivity.firstOpen(rows, done) == 2, "jumps to step 2");
        done.add(2);
        check(MainActivity.firstOpen(rows, done) == 3, "jumps to ROUTE 1 heading");
        done.add(3);
        check(MainActivity.firstOpen(rows, done) == 4, "all done -> last row");

        // PokeMMO's Wild Encounters lists a region's places A to Z, numbers by value
        check(WildScreen.natural("Route 2").compareTo(WildScreen.natural("Route 10")) < 0, "Route 2 before Route 10");
        check(WildScreen.natural("Mt. Moon").compareTo(WildScreen.natural("Route 1")) < 0, "names A to Z");

        // a Pokémon found several ways shows its best chance: the highest percentage, else a word, else the first
        check("40%".equals(MonGroups.best(Arrays.asList("5%", "40%", "33.33%", "--"))), "best chance is the highest");
        check("Lure".equals(MonGroups.best(Arrays.asList("--", "Lure", "Special"))), "a word when no percentage");
        check("--".equals(MonGroups.best(Arrays.asList("--", "--"))), "-- when found at no time");

        // Hunt on an Atlas map that shows several places (a hole and its route): one scope key names them all
        String two = "Hoenn|route 101 hole" + Dex.PLACES + "Hoenn|route 101";
        check(Dex.inPlaces(two, "Hoenn|route 101") && Dex.inPlaces(two, "Hoenn|route 101 hole"), "both places in the scope");
        check(!Dex.inPlaces(two, "Hoenn|route 10") && !Dex.inPlaces(null, "Hoenn|route 101"), "no other place, no scope");

        // catch chances, checked by hand against the formula on PokeMMO Hub's pokedex page
        check(Dex.catchChance(255, 40, true, 1, false) == 33.3, "Pidgey, Poké Ball, full HP");
        check(Dex.catchChance(255, 40, false, 1, false) == 98.3, "Pidgey, Poké Ball, 1 HP");
        check(Dex.catchChance(255, 40, true, 1, true) == 66.7, "Pidgey, Poké Ball, full HP, asleep");
        check(Dex.catchChance(255, 40, false, 1, true) == 100, "Pidgey, Poké Ball, 1 HP, asleep caps at 100");
        check(Dex.catchChance(255, 40, true, 1.5, false) == 50, "Pidgey, Great Ball, full HP");
        check(Dex.catchChance(45, 45, true, 1, false) == 5.9, "Bulbasaur, Poké Ball, full HP");
        check(Dex.catchChance(45, 45, false, 1, false) == 17.4, "Bulbasaur, Poké Ball, 1 HP");
        // the guides' games, worked by hand from each game's code (Bulbasaur: catch rate 45, base HP 45)
        check(Catch.chance(Catch.GEN1, Catch.POKE, 45, 45, true, false) == 6.1, "Gen 1, Poké Ball: 46/256 x 87/256");
        check(Catch.chance(Catch.GEN1, Catch.POKE, 45, 45, true, true) == 15.9, "Gen 1, asleep: 25 sure, then as above");
        check(Catch.chance(Catch.YELLOW_LEGACY, Catch.POKE, 45, 45, true, false) == 18.0, "Yellow Legacy: HP factor 4, so 46/256");
        check(Catch.chance(Catch.GEN2, Catch.POKE, 45, 45, true, false) == 6.3, "Gen 2: (15 + 1) / 256");
        check(Catch.chance(Catch.GEN2, Catch.POKE, 45, 45, true, true) == 10.2, "Gen 2, asleep: (15 + 10 + 1) / 256");
        check(Catch.chance(Catch.GEN2, Catch.ULTRA, 255, 45, true, false) == 33.6, "Gen 2, Ultra Ball caps 510 at 255: 86 / 256");
        check(Catch.chance(Catch.POLISHED, Catch.POKE, 45, 45, true, false) == 11.8, "Polished: a 15, wobble 150, (150/256)^4");
        check(Catch.chance(Catch.GEN3, Catch.POKE, 45, 45, true, false) == 6.2, "Gen 3: odds 15, shake 32767");
        check(Catch.chance(Catch.GEN3, Catch.POKE, 45, 45, true, true) == 12.3, "Gen 3, asleep: odds 30, shake 38835");
        check(Catch.chance(Catch.GEN3, Catch.POKE, 255, 40, true, false) == 33.7, "Gen 3 Pidgey: odds 85, shake 49931");
        check(Catch.chance(Catch.EXPANSION, Catch.POKE, 45, 45, true, true) == 16.8, "expansion, asleep x2.5: odds 37, shake 41942");
        check(Catch.chance(Catch.EXPANSION, Catch.QUICK, 45, 45, true, false) == 33.7, "expansion Quick Ball x5: odds 75, shake 49931");
        check(Catch.engine("crystal-legacy") == Catch.GEN2 && Catch.engine("rowe") == Catch.EXPANSION
                && Catch.engine("ash-gray") == Catch.GEN3, "which maths a guide uses");
        check(Dex.percent(50).equals("50%") && Dex.percent(33.3).equals("33.3%"), "percent text");
        check(Dex.levels(17, 17).equals("17") && Dex.levels(2, 5).equals("2-5"), "level text");
        check(Dex.number(16).equals("#016"), "dex number text");
        check(Dex.dexLine(10, new int[]{10, 24, 0, 0, 208}).equals("National #010 · Kanto #010 · Johto #024 · Unova #208"), "regional dex line");

        check(Dex.clean("MT. MOON").equals("mt moon") && Dex.clean("Route 24").equals(Dex.clean("ROUTE 24")), "place names compare alike");

        // a point inside and outside Route 1's shape on the Kanto map
        float[] xs = {479, 478, 575, 570}, ys = {1256, 1060, 1057, 1243};
        check(Dex.inside(xs, ys, 520, 1150), "point inside a place");
        check(!Dex.inside(xs, ys, 600, 1150) && !Dex.inside(xs, ys, 520, 1300), "points outside a place");

        // rarity words follow the percentage
        check("Very Common".equals(Filters.rarityWord("20%")) && "Common".equals(Filters.rarityWord("15%")), "rarity bands, upper");
        check("Uncommon".equals(Filters.rarityWord("5%")) && "Rare".equals(Filters.rarityWord("2.5%")) && "Very Rare".equals(Filters.rarityWord("1%")), "rarity bands, lower");
        check("Lure".equals(Filters.rarityWord("Lure")) && Filters.rarityWord("--") == null, "rarity words that aren't numbers");

        // the three chip states, on Pidgey at Route 1 in spring: 40% morning, 50% day, 10% night
        Filters f = new Filters();
        check(f.rowPasses("Grass", 0, "Spring", "40%", "50%", "10%"), "no filters: everything passes");
        f.season.set("Winter", Filters.ONLY);
        check(!f.rowPasses("Grass", 0, "Spring", "40%", "50%", "10%") && f.rowPasses("Grass", 0, "Any", "5%", "5%", "5%"), "show only Winter");
        f.clear();
        f.season.set("Spring", Filters.HIDE);
        check(!f.rowPasses("Grass", 0, "Spring", "40%", "50%", "10%") && f.rowPasses("Grass", 0, "Summer", "40%", "50%", "10%"), "hide Spring");
        f.clear();
        f.method.set("Water", Filters.ONLY);
        check(!f.rowPasses("Grass", 0, "Spring", "40%", "50%", "10%") && !f.rowPasses("Grass", 3, "Spring", "50%", "50%", "--"), "show only Water leaves out grass and hordes");
        f.clear();
        f.rarity.set("Common", Filters.ONLY);
        check(f.rowPasses("Grass", 0, "Spring", "40%", "50%", "10%"), "show only Common: it is Common at night");
        f.time.set("Night", Filters.HIDE);
        check(!f.rowPasses("Grass", 0, "Spring", "40%", "50%", "10%"), "show only Common but hide Night: Very Common the rest of the day");
        f.clear();
        f.rarity.set("Very Common", Filters.HIDE);
        check(f.rowPasses("Grass", 0, "Spring", "40%", "50%", "10%"), "hide Very Common: still shown, it is Common at night");
        f.rarity.set("Common", Filters.HIDE);
        check(!f.rowPasses("Grass", 0, "Spring", "40%", "50%", "10%"), "hide Very Common and Common: every rarity it has is hidden");
        f.clear();
        f.time.set("Night", Filters.ONLY);
        check(!f.rowPasses("Grass", 0, "Spring", "40%", "50%", "--") && f.rowPasses("Grass", 0, "Spring", "--", "--", "35%"), "show only Night");
        f.clear();
        f.type.set("Bug", Filters.HIDE);
        check(!f.monPasses("Butterfree", "Bug", "Flying") && f.monPasses("Pidgey", "Normal", "Flying"), "hide Bug hides Bug/Flying too");
        f.type.set("Flying", Filters.ONLY);
        check(f.monPasses("Pidgey", "Normal", "Flying") && !f.monPasses("Rattata", "Normal", null), "show only Flying");
        f.name = "pid";
        check(f.monPasses("Pidgey", "Normal", "Flying") && !f.monPasses("Spearow", "Normal", "Flying"), "name filter");
        f.rarity.cycle("Rare"); f.rarity.cycle("Rare");
        check(f.rarity.get("Rare") == Filters.HIDE, "a chip cycles off -> show only -> hide");
        Filters g = new Filters();
        g.decode(f.encode());
        check(g.encode().equals(f.encode()) && g.type.get("Bug") == Filters.HIDE && g.name.equals("pid"), "filters survive saving");

        // the game's clock, against three readings taken from the running game on 2026-11-26 (UTC time -> game time)
        check(Filters.gameMinutes((16 * 3600 + 18 * 60 + 53) * 1000L) == 17 * 60 + 15, "16:18:53 UTC was 17:15 in game");
        check(Filters.gameMinutes((16 * 3600 + 28 * 60 + 35) * 1000L) == 17 * 60 + 54, "16:28:35 UTC was 17:54 in game");
        check(Filters.gameMinutes((17 * 3600 + 4 * 60 + 36) * 1000L) == 20 * 60 + 18, "17:04:36 UTC was 20:18 in game");
        check(Filters.timeOfDay(20 * 60 + 18).equals("Day") && Filters.timeOfDay(21 * 60).equals("Night") && Filters.timeOfDay(4 * 60).equals("Morning"), "time-of-day bands");
        check(Filters.seasonOf(1795651200000L).equals("Autumn"), "November 2026 was Autumn in game");
        check(Filters.seasonOf(1799971200000L).equals("Spring"), "January is Spring");
        // release tags as the updater compares them; build.sh derives the version code the same way
        check(Updater.code("v1.1.0") == 10100 && Updater.code("1.2.3") == 10203 && Updater.code("V2.0.10") == 20010, "release tags");
        check(Updater.code("v1.10.0") > Updater.code("v1.9.9") && Updater.code("v2.0.0") > Updater.code("v1.99.99"), "newer tags are bigger");
        check(Stats.count("", "unbound").equals("unbound:1") && Stats.count("unbound:1,prism:2", "prism").equals("unbound:1,prism:3")
                && Stats.count("unbound:1", "pokemmo").equals("unbound:1,pokemmo:1"), "guide open counts");
        check(Stats.model("AYN", "AYN Thor").equals("AYN Thor") && Stats.model("Google", "Pixel 8").equals("Google Pixel 8"), "stats model name");
        String ping = Stats.link("abc", "1.2.2", "AYN Thor", 33, "unbound:2", "java.lang.X: a&b=c\n\tat Y");
        check(ping.startsWith(Stats.PING + "?id=abc&v=1.2.2&m=AYN+Thor&a=33&g=unbound%3A2&c=java.lang.X%3A+a%26b%3Dc"), "stats link is encoded");
        check(!Stats.link("abc", "1", "m", 33, "", null).contains("&c="), "no crash, no c");
        check(Stats.crash(new RuntimeException("boom")).startsWith("java.lang.RuntimeException: boom\nat SelfCheck.main"), "crash is short");
        check(Updater.code("v1.2") == -1 && Updater.code("latest") == -1 && Updater.code("v1.100.0") == -1, "tags that aren't versions");
        // a pack's zip may only write inside the pack's own folder
        java.io.File dir = new java.io.File(System.getProperty("java.io.tmpdir"), "pack-check");
        try {
            check(Packs.inside(dir, "sprites/001.png").getPath().endsWith("pack-check" + java.io.File.separator + "sprites" + java.io.File.separator + "001.png"), "a normal file stays inside");
            check(Packs.inside(dir, "/etc/evil").getPath().contains("pack-check"), "an absolute name lands inside too");
            for (String bad : new String[]{"../evil", "sprites/../../evil", "..", "../pack-check-other/x"}) {
                boolean refused = false;
                try { Packs.inside(dir, bad); } catch (java.io.IOException e) { refused = true; }
                check(refused, "refuses " + bad);
            }
        } catch (java.io.IOException e) { throw new AssertionError(e); }
        check(Packs.hex(new byte[]{0, 15, (byte) 255}).equals("000fff"), "sha256 as hex");
        check(Packs.size(4_200_000).equals("4.2 MB") && Packs.size(512_000).equals("512 kB") && Packs.size(10).equals("1 kB"), "pack sizes");
        // installed guides offered an update: only those installed and older than packs.json, in its order
        java.util.Map<String, Integer> have = new java.util.HashMap<>(), feed = new java.util.LinkedHashMap<>();
        have.put("mmo", 0); have.put("ash-gray", 2015050908); have.put("ceruleum", 2026112208);
        feed.put("brisk-emerald", 2026112208); feed.put("ceruleum", 2026112208); feed.put("ash-gray", 2015050909);
        check(Packs.updates(have, feed).equals(Arrays.asList("ash-gray")), "only an older installed guide is updated");
        feed.put("ceruleum", 2026120108);
        check(Packs.updates(have, feed).equals(Arrays.asList("ceruleum", "ash-gray")), "guide updates in the feed's order");
        // a guide paused for new downloads: greyed with its message when not installed, updated like any other when it is
        check(Packs.state(true, false, 0, 2026120908).equals("paused"), "not installed and paused: greyed, says why");
        have.put("ghost-grey", 2026120108); feed.put("ghost-grey", 2026120908); // a paused guide stays in "packs", so it's offered like any other
        check(Packs.updates(have, feed).contains("ghost-grey") && Packs.state(true, true, 2026120108, 2026120908).equals("update available"), "installed and paused: update offered");
        check(Packs.state(true, true, 2026120908, 2026120908).equals("downloaded"), "installed and paused, up to date: a normal downloaded row");
        check(Packs.state(false, false, 0, 2026120908).equals(""), "marker dropped: a normal row to tick");
        // what's new: notes newer than the version last seen, up to the installed one
        check(WhatsNew.unseen("1.1.0", "1.0.0", "1.1.0") && !WhatsNew.unseen("1.0.0", "1.0.0", "1.1.0"), "only versions after the one seen");
        check(WhatsNew.unseen("1.0.1", "1.0.0", "1.2.0") && WhatsNew.unseen("1.2.0", "1.0.0", "1.2.0"), "skipped versions show too");
        check(!WhatsNew.unseen("1.3.0", "1.0.0", "1.2.0"), "never a version newer than the installed one");
        check(WhatsNew.unseen("1.0.0", null, "1.2.0") && WhatsNew.unseen("1.10.0", "1.9.0", "1.10.0"), "nothing seen yet; 1.10 is after 1.9");
        System.out.println("self-check ok");

        // Follow: a SaveBlock1 passes only with your map and spot on the guide's maps, and its map references fit too
        java.util.Map<String, int[]> gen3 = new java.util.HashMap<>();
        gen3.put("0.0", new int[]{30, 30}); gen3.put("0.9", new int[]{20, 20}); gen3.put("3.1", new int[]{10, 10});
        Follow f3 = new Follow(gen3, 0, 0, null);
        byte[] sb = new byte[44];
        sb[0] = 5; sb[2] = 7; sb[4] = 0; sb[5] = 9;           // x 5, y 7 on map 0.9
        for (int w = 12; w <= 36; w += 8) { sb[w] = -1; sb[w + 1] = -1; }
        sb[28] = 3; sb[29] = 1;                                // last Pokémon Center: 3.1
        for (int i = 6; i < 44; i += 8) { sb[i] = 4; sb[i + 2] = 6; } // the warps' spots
        check(f3.saveBlock(sb, 0) == 2, "SaveBlock1: map, spot and one map reference");
        sb[0] = 25;
        check(f3.saveBlock(sb, 0) == 0, "SaveBlock1: a spot off its map fails");
        sb[0] = 5; sb[12] = 7; sb[13] = 7;
        check(f3.saveBlock(sb, 0) == 2, "SaveBlock1: a map reference the Atlas leaves out neither counts nor fails");
        sb[28] = 3; sb[29] = 1; sb[32] = 12;                   // 3.1 is 10 steps wide: x 12 is off it
        check(f3.saveBlock(sb, 0) == 0, "SaveBlock1: a map reference with its spot off its map fails");
        sb[28] = 1; sb[29] = 1; sb[32] = 4;                    // Emerald Rogue: every reference at its hub, 1.1
        check(f3.saveBlock(sb, 0) == 1, "SaveBlock1: your map and spot alone score 1 (what a guide's own pointer needs)");
        // Emerald Rogue's run: the layout measured in mGBA (tools/import_exrom.py ROGUE_RUN), one run in, room 5
        local.thor.mmochecklist.RogueRun rr = new local.thor.mmochecklist.RogueRun();
        rr.wild = 24; rr.grass = 9; rr.water = 3; rr.room = 2135; rr.rooms = 8; rr.roomSize = 16; rr.count = 557;
        rr.x = 0; rr.idx = 4; rr.param = 8; rr.type = 14;
        rr.types = new String[]{"", "Route", "Rest stop", "Legendary", "", "", "Wild den", "", "", "", "", "", "", "", "", "", "Boss"};
        rr.routes = new String[23]; rr.routes[2] = "6.3"; rr.routes[22] = "6.24";
        rr.rests = new String[]{"7.3", "7.2", "7.4"}; rr.species.put(959, "Tinkaton"); rr.species.put(714, "Noibat");
        byte[] runB = new byte[2136], pathB = new byte[558];
        int[][] rooms = {{0, 16, 0, 135}, {1, 0, 0, 0}, {2, 2, 2, 0}, {3, 1, 2, 1}, {4, 2, 1, 0}, {5, 1, 22, 1}}; // x, type, idx, param
        for (int i = 0; i < rooms.length; i++) {
            int o = 8 + 16 * i;
            pathB[o] = (byte) rooms[i][0]; pathB[o + 14] = (byte) rooms[i][1]; pathB[o + 4] = (byte) rooms[i][2]; pathB[o + 8] = (byte) rooms[i][3];
        }
        pathB[557] = 6; runB[2135] = 5;
        runB[24] = (byte) 959; runB[25] = (byte) (959 >> 8); runB[26] = (byte) 714; runB[27] = (byte) (714 >> 8);
        local.thor.mmochecklist.RogueRun.State st = rr.decode(runB, pathB);
        check(st != null && st.here.equals("6.24"), "Rogue: you're in room 5, route 22, map 6.24");
        check(st.wild.size() == 2 && st.wild.get(0)[1].equals("Tinkaton") && st.wild.get(0)[0].equals("Grass"), "Rogue: this route's wild Pokémon");
        check(st.ahead.size() == 4 && st.ahead.get(0).get(0).map.equals("7.2") && st.ahead.get(1).get(0).map.equals("6.3")
                && st.ahead.get(3).get(0).label.equals("Boss") && st.ahead.get(3).get(0).map == null, "Rogue: the steps ahead, the crossing left out");
        check(st.ahead.get(1).get(0).note.startsWith("No wild Pokémon yet"), "Rogue: a route ahead says it has no wild Pokémon yet");
        runB[2135] = 6;
        check(rr.decode(runB, pathB) == null, "Rogue: a room past the path's end is no run");
        runB[2135] = 5; pathB[557] = 0;
        check(rr.decode(runB, pathB) == null && rr.decode(null, pathB) == null, "Rogue: no path, or nothing read, is no run");
        java.util.Map<String, int[]> gen1 = new java.util.HashMap<>();
        gen1.put("12", new int[]{10, 18});
        Follow f1 = new Follow(gen1, 0, 0, null);
        check(f1.fitsGb(new byte[]{12, 0, 0, 17, 9}, 0) && !f1.fitsGb(new byte[]{12, 0, 0, 18, 9}, 0), "Game Boy: map, then y and x");
        check(!f1.fitsGb(new byte[]{12, 0, 0, 0, 0}, 0), "Game Boy: 0,0 is cleared memory, not you");
        // the item finder: flag n is byte n / 8, bit n % 8 (FireRed's hidden items from 0x3E8: byte 125)
        byte[] fl = new byte[0x200];
        fl[0x3EA / 8] = (byte) (1 << (0x3EA % 8));
        check(ItemFinder.picked(fl, 0x3EA) && !ItemFinder.picked(fl, 0x3E9) && !ItemFinder.picked(null, 0x3EA), "flag bits");

        // save files: Red/Blue/Yellow and Crystal Pokédexes at their places, a GBA one in the newer of two slots
        byte[] gb = new byte[0x8000];
        java.util.Arrays.fill(gb, (byte) 0xFF);
        check(SaveFile.caught(gb, 151) == null && SaveFile.caught(gb, 251) == null, "blank SRAM has no Pokédex");
        java.util.Arrays.fill(gb, 0x25A3, 0x25A3 + 38, (byte) 0);
        gb[0x25A3 + 3] = 1; gb[0x25A3 + 19 + 3] = 1; gb[0x25A3 + 19] = 1; // caught #25, seen #1 and #25
        check(Arrays.equals(SaveFile.caught(gb, 151), new int[]{25}), "gen 1 Pokédex");
        gb[0x25A3 + 19 + 3] = 0;
        check(SaveFile.caught(gb, 151) == null, "caught but not seen is no Pokédex");
        byte[] gs = new byte[0x8000];
        gs[0x2A27 + 18] = (byte) 0x80; gs[0x2A27 + 32 + 18] = (byte) 0x80;
        check(Arrays.equals(SaveFile.caught(gs, 251), new int[]{152}), "Crystal Pokédex");
        byte[] gba = new byte[0x20000];
        for (int slot = 0; slot < 2; slot++) {
            int o = slot * 14 * 0x1000;
            gba[o + 0xFF8] = 0x25; gba[o + 0xFF9] = 0x20; gba[o + 0xFFA] = 0x01; gba[o + 0xFFB] = 0x08; gba[o + 0xFFC] = (byte) (slot + 1);
            gba[o + 0x28 + slot] = 1; gba[o + 0x5C + slot] = 1; // slot 0 caught #1, slot 1 (newer) caught #9
        }
        check(Arrays.equals(SaveFile.caught(gba, 386), new int[]{9}), "GBA Pokédex from the newer slot");
        check(SaveFile.caught(gba, 1025) == null, "a grown Pokédex isn't read");
        gen3.put("0.0", new int[]{30, 30});
        check(f3.saveBlock(new byte[44], 0) == 0, "SaveBlock1: all zeros is cleared memory");

        // PokeMMO doesn't run in RetroArch: its built-in Atlas carries none of Follow's or the item finder's fields
        String atlas = new String(java.nio.file.Files.readAllBytes(java.nio.file.Paths.get("assets/atlas/atlas.json")), "UTF-8");
        check(!atlas.contains("\"rom\":") && !atlas.contains("\"crop\":") && !atlas.contains("\"flagsAt\":") && !atlas.matches("(?s).*\"f\": ?-?\\d.*"),
                "the built-in Atlas has no Follow fields");

        // ticks made before any character: the app's own statements on a real SQLite file (the Mac's sqlite3), as progress.db has them
        java.io.File db = java.io.File.createTempFile("ticks", ".db");
        db.delete();
        String script = "CREATE TABLE caught(save TEXT, mon INTEGER, PRIMARY KEY(save, mon));"
                + "INSERT INTO caught VALUES ('pokemmo:-1', 1), ('pokemmo:-1', 2), ('pokemmo:7', 2);";
        for (String q : MainActivity.ADOPT_TICKS) script += q.replace("?", "'pokemmo:7'") + ";";
        script += "SELECT group_concat(mon) || '/' || (SELECT count(*) FROM caught WHERE save = 'pokemmo:-1') FROM caught WHERE save = 'pokemmo:7';";
        Process sq = new ProcessBuilder("sqlite3", db.getPath(), script).redirectErrorStream(true).start();
        String got = new String(sq.getInputStream().readAllBytes(), "UTF-8").trim();
        sq.waitFor();
        db.delete();
        check(got.equals("1,2/0"), "ticks made before a character move to the first one added (got " + got + ")");

        // download errors in plain words: a dropped connection as the Thor showed it, offline, ours, and one with no text
        check(Packs.why(new java.io.IOException("unexpected end of stream on com.android.okhttp.Address@2595a2c7", new java.io.EOFException()))
                .equals("the connection was cut off"), "a dropped connection, not Android's raw words");
        check(Packs.why(new java.net.UnknownHostException("dl.getthordex.com")).equals("no connection"), "offline says no connection");
        check(Packs.why(new java.io.IOException("download answered 404")).equals("download answered 404"), "our own words stay");
        check(Packs.why(new IllegalStateException()).equals("IllegalStateException"), "an error with no text is never empty");

        // Atlas "Other areas": a map is listed under the regions of its own game (PokeMMO's atlas.json "packs")
        List<Object[]> packs = Arrays.asList(new Object[]{0, "mmo-kanto"}, new Object[]{392, "mmo-hoenn"});
        check("mmo-kanto".equals(AtlasScreen.blockOf(packs, 2)) && "mmo-hoenn".equals(AtlasScreen.blockOf(packs, 392)), "a map's game by its id");
        check(AtlasScreen.blockOf(new java.util.ArrayList<>(), 5) == null, "a guide without packs lists all its other areas");
        // the Atlas search: texts normalized once, every word must be in one text; a section lists at most 50 rows
        String pokeTxt = AtlasScreen.norm("Pokémon League · Part 2");
        check(AtlasScreen.hasAll(pokeTxt, AtlasScreen.norm("pokemon  part").split("\\s+")) && !AtlasScreen.hasAll(pokeTxt, new String[]{"league", "3"}), "search words, accents ignored");
        check(AtlasScreen.shownOf(1783).equals("50 of 1,783 shown. Type more to narrow it down."), "a capped search says how many it found");
        // the Atlas's open map, saved per guide: found by its number, else by title and region after an update; else none
        List<String> mapKeys = Arrays.asList("Eterna City · South\tSinnoh", "Eterna City · Gym\tSinnoh", "Route 1\tKanto");
        check(AtlasScreen.savedIndex(mapKeys, "1\tEterna City · Gym\tSinnoh") == 1, "the saved map by its number");
        check(AtlasScreen.savedIndex(mapKeys, "2\tEterna City · Gym\tSinnoh") == 1, "renumbered by an update: found by title and region");
        check(AtlasScreen.savedIndex(mapKeys, "1\tEterna City · Gym 2F\tSinnoh") == -1, "removed by an update: back to the region");
        check(AtlasScreen.savedIndex(mapKeys, "") == -1 && AtlasScreen.savedIndex(mapKeys, null) == -1, "nothing saved: the region");

        // the maps offer after an update, launch by launch (MainActivity: updated = an earlier version ran here)
        check(Regions.afterUpdate(false, false, true, true, false) == Regions.SPENT, "a new install's first launch spends the offer");
        check(Regions.afterUpdate(true, true, true, true, false) == Regions.NOT_NOW, "so its second launch, which looks updated, isn't offered");
        check(Regions.afterUpdate(true, false, true, true, false) == Regions.OFFER, "an upgrader without maps is offered them");
        check(Regions.afterUpdate(true, false, true, true, true) == Regions.SPENT, "not if a region is downloaded already");
        check(Regions.afterUpdate(true, false, false, true, false) == Regions.NOT_NOW, "a hack guide open: offered when PokeMMO is");
    }
}
