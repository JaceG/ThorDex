package local.thor.mmochecklist;

import android.view.Gravity;
import android.view.View;
import android.view.ViewGroup;
import android.widget.Button;
import android.widget.LinearLayout;
import android.widget.ListView;
import android.widget.PopupMenu;
import android.widget.TextView;

import java.util.ArrayList;
import java.util.List;
import java.util.Locale;

/** The Map tab: a region map on the left, and the Pokémon at the place you tapped on the right. */
final class MapScreen {
    static final int MATCH = ViewGroup.LayoutParams.MATCH_PARENT, WRAP = ViewGroup.LayoutParams.WRAP_CONTENT;

    final Base a;
    final Dex dex;
    final LinearLayout root;
    final MapView map;
    final Button regionBtn, mapBtn;
    final LinearLayout panel;
    final TextView spotChip;
    Dex.MapInfo current;
    Dex.Shape selected;
    String part; // one part of the selected place ("Mt. Moon (B1F)") whose Pokémon are listed, or null for all
    List<Dex.Shape> shapes = new ArrayList<>();
    Dex.Mon spot; // the Pokémon whose places are lit up after "Show on map", or null
    final Regions.Offer offer; // over the map when its region's pictures aren't downloaded

    MapScreen(Base a, Dex dex) {
        this.a = a;
        this.dex = dex;
        root = a.vbox();

        LinearLayout bar = a.hbox();
        bar.setGravity(Gravity.CENTER_VERTICAL);
        bar.setPadding(a.dp(8), a.dp(6), a.dp(8), a.dp(6));
        bar.setBackgroundColor(MainActivity.BAR);
        regionBtn = a.button("");
        regionBtn.setOnClickListener(v -> pick(regionBtn, true));
        mapBtn = a.button("");
        mapBtn.setOnClickListener(v -> pick(mapBtn, false));
        bar.addView(regionBtn);
        bar.addView(mapBtn);
        spotChip = a.chip("", Filters.ONLY);
        spotChip.setOnClickListener(v -> { spot = null; refresh(); });
        LinearLayout.LayoutParams chipAt = new LinearLayout.LayoutParams(WRAP, WRAP);
        chipAt.leftMargin = a.dp(8);
        bar.addView(spotChip, chipAt);
        bar.addView(new View(a), new LinearLayout.LayoutParams(0, 0, 1));
        a.addPaneButtons(bar, this);
        root.addView(bar);

        LinearLayout body = a.hbox();
        map = new MapView(a);
        map.listener = this::tapped;
        android.widget.FrameLayout stack = new android.widget.FrameLayout(a);
        stack.addView(map);
        offer = new Regions.Offer(a);
        stack.addView(offer.root);
        body.addView(stack, new LinearLayout.LayoutParams(0, MATCH, 1));
        panel = a.vbox();
        panel.setBackgroundColor(MainActivity.PANE);
        panel.setPadding(a.dp(8), a.dp(8), a.dp(8), 0);
        body.addView(panel, new LinearLayout.LayoutParams(a.dp(174), MATCH));
        root.addView(body, new LinearLayout.LayoutParams(MATCH, 0, 1));

        show(byId(a.prefs.getString("map", null)));
    }

    Dex.MapInfo byId(String id) {
        for (Dex.MapInfo m : dex.maps()) if (m.id.equals(id)) return m;
        return mainMapOf(a.prefs.getString("region", MainActivity.REGIONS[0]));
    }

    /** A region's first map is its main one. */
    Dex.MapInfo mainMapOf(String region) {
        for (Dex.MapInfo m : dex.maps()) if (m.region.equals(region)) return m;
        return dex.maps().get(0);
    }

    List<Dex.MapInfo> mapsOf(String region) {
        List<Dex.MapInfo> out = new ArrayList<>();
        for (Dex.MapInfo m : dex.maps()) if (m.region.equals(region)) out.add(m);
        return out;
    }

    void show(Dex.MapInfo m) {
        current = m;
        selected = null;
        a.prefs.edit().putString("map", m.id).apply();
        regionBtn.setText(m.region + " ▾");
        mapBtn.setText(m.name + " ▾");
        mapBtn.setVisibility(mapsOf(m.region).size() > 1 ? View.VISIBLE : View.GONE);
        // shortcut: decoded on the main thread (about a quarter of a second for the largest map); move it to a
        // background thread if switching maps ever feels sticky
        shapes = dex.shapes(m.id);
        android.graphics.Bitmap image = dex.mapImage(m); // none until its region is downloaded, or if the copy doesn't match
        map.setMap(image, m.width, m.height, shapes, dex.markers(m.id));
        offer.show(Regions.of(a, m.region), image == null);
        refresh();
    }

    /** A region was downloaded or removed: its picture, or the offer to download it. */
    void regionsChanged() {
        Dex.Shape keep = selected;
        show(current);
        selected = keep;
        refresh();
    }

    /** Called whenever the filters may have changed, and when the tab is shown. */
    void refresh() {
        // the map follows the checklist's region, but only when that region changes, so wandering off to
        // another region on the map isn't undone by switching tabs
        String region = a.prefs.getString("region", MainActivity.REGIONS[0]);
        if (!region.equals(a.prefs.getString("mapFollowed", null))) {
            a.prefs.edit().putString("mapFollowed", region).apply();
            if (!region.equals(current.region)) { show(mainMapOf(region)); return; }
        }
        spotChip.setVisibility(spot == null ? View.GONE : View.VISIBLE);
        if (spot != null) spotChip.setText(spot.name + "  ✕");
        map.setLit(spot != null ? spotPlaces() : a.filters.narrowing() ? dex.placesMatching(a.filters) : null);
        map.setShowMarkers(a.filters.markers);
        map.setSelected(selected);
        fillPanel();
    }

    /** For Back: the map, the place picked on it (by id: a rebuilt screen has its own shapes), its part, the lit Pokémon. */
    Object[] save() { return new Object[]{current.id, selected == null ? null : selected.id, part, spot}; }

    void restore(Object[] s) {
        if (!current.id.equals(s[0])) show(byId((String) s[0]));
        selected = null;
        for (Dex.Shape x : shapes) if (x.id != null && x.id.equals(s[1])) selected = x;
        part = (String) s[2];
        spot = (Dex.Mon) s[3];
        refresh();
        if (selected != null) map.centreOn(selected);
    }

    /** The places where the spotted Pokémon is found, after the filters. */
    java.util.Set<String> spotPlaces() {
        java.util.Set<String> keys = new java.util.HashSet<>();
        for (Dex.Row r : dex.rowsFor(spot, a.filters)) keys.add(r.locKey);
        return keys;
    }

    /** From an entry's "Show on map": light up every place this Pokémon is found, on a map that has one. */
    void showMon(Dex.Mon m) {
        spot = m;
        selected = null;
        java.util.Set<String> keys = spotPlaces();
        if (litShapes(keys).isEmpty()) { // nothing on this map: go to the map that has the most of its places
            String best = dex.bestMapFor(keys);
            if (best != null) show(byId(best));
            else a.toast(keys.isEmpty() ? m.name + " has no places that match your filters" : "None of " + m.name + "'s places are on the maps");
        }
        refresh();
        // bring what was lit into view: one place gets centred, several get the whole map
        List<Dex.Shape> lit = litShapes(keys);
        if (lit.size() == 1) map.centreOn(lit.get(0)); else if (lit.size() > 1) map.showAll();
    }

    List<Dex.Shape> litShapes(java.util.Set<String> keys) {
        List<Dex.Shape> out = new ArrayList<>();
        for (Dex.Shape s : shapes) if (s.locKey != null && keys.contains(s.locKey)) out.add(s);
        return out;
    }

    /** From a location row or a checklist heading: jump to one place and select it. */
    void showPlace(Dex.Place p) {
        if (!current.id.equals(p.mapId)) show(byId(p.mapId));
        selected = null;
        for (Dex.Shape s : shapes) if (s.id != null && s.id.equals(p.areaId)) selected = s;
        if (selected != null) map.centreOn(selected); else map.centreOn(p.x, p.y); // a town with only a marker
        map.setSelected(selected);
        fillPanel();
    }

    void pick(Button anchor, boolean regions) {
        PopupMenu menu = new PopupMenu(a, anchor);
        if (regions) for (String r : MainActivity.REGIONS) menu.getMenu().add(r);
        else for (Dex.MapInfo m : mapsOf(current.region)) menu.getMenu().add(m.name);
        menu.setOnMenuItemClickListener(item -> {
            String picked = item.getTitle().toString();
            if (regions) show(mainMapOf(picked));
            else for (Dex.MapInfo m : mapsOf(current.region)) if (m.name.equals(picked)) show(m);
            return true;
        });
        menu.show();
    }

    void tapped(Dex.Shape s) {
        if (s != null && s.target != null) { // a spot that leads to another map (an island, a cave)
            for (Dex.MapInfo m : dex.maps()) if (m.id.equals(s.target)) { show(m); return; }
            return;
        }
        selected = s;
        part = null;
        map.setSelected(s);
        fillPanel();
    }

    void fillPanel() {
        // on the top screen's Hunt layout the pane beside the map lists the place's Pokémon instead
        if (a.placePicked(selected)) { panel.setVisibility(View.GONE); return; }
        panel.removeAllViews();
        if (selected == null) {
            TextView hint = dim(a.label("Tap a place on the map to see its Pokémon.", 15, false, 0));
            panel.addView(hint);
            if (spot != null) panel.addView(dim(a.label("Lit places are where " + spot.name + " is found.", 13, false, 8)));
            else if (a.filters.narrowing()) panel.addView(dim(a.label("Lit places have a Pokémon that matches your filters.", 13, false, 8)));
            return;
        }
        List<Dex.Row> all = dex.rowsAt(selected.locKey, a.filters), rows = new ArrayList<>();
        java.util.Set<String> parts = new java.util.LinkedHashSet<>();
        for (Dex.Row r : all) parts.add(r.place);
        if (!parts.contains(part)) part = null;
        for (Dex.Row r : all) if (part == null || part.equals(r.place)) rows.add(r);
        TextView title = a.label(selected.name.toUpperCase(Locale.US), 15, true, 0);
        title.setTextColor(MainActivity.ACCENT);
        panel.addView(title);
        String kind = selected.kind == null ? "" : selected.kind + " · ";
        panel.addView(dim(a.label(kind + count(rows), 13, false, 0)));
        if (rows.isEmpty()) {
            String why = selected.locKey == null ? "No encounter data for this place."
                    : a.filters.activeCount() > 0 ? "Nothing here matches your filters." : "No wild Pokémon here.";
            panel.addView(dim(a.label(why, 13, false, 8)));
            return;
        }
        if (parts.size() > 1) panel.addView(parts(parts));
        panel.addView(dim(a.label("Morning · Day · Night", 13, false, 6)));
        ListView list = new ListView(a);
        list.setDivider(new android.graphics.drawable.ColorDrawable(0x00000000)); // a gap between the tiles
        list.setDividerHeight(a.dp(5));
        MonGroups groups = new MonGroups(a, dex, new String[]{"Morning", "Day", "Night"}, true);
        groups.set(rows);
        list.setAdapter(groups);
        // tapping a Pokémon opens its entry at this place
        list.setOnItemClickListener((p, v, pos, id) -> a.openEntry(groups.mon(pos), selected.locKey));
        panel.addView(list, new LinearLayout.LayoutParams(MATCH, 0, 1));
    }

    /** The place's parts (a cave's floors), as the Atlas lists a cave's other maps: a chip each lists only its Pokémon. */
    View parts(java.util.Set<String> parts) {
        LinearLayout row = a.hbox();
        String prefix = selected.name + " (";
        List<String> labels = new ArrayList<>();
        labels.add(null);
        labels.addAll(parts);
        for (String p : labels) {
            String text = p == null ? "All parts" : p.startsWith(prefix) && p.endsWith(")") ? p.substring(prefix.length(), p.length() - 1) : p;
            TextView chip = a.chip(text, java.util.Objects.equals(p, part) ? Filters.ONLY : Filters.OFF);
            chip.setOnClickListener(v -> { part = p; fillPanel(); });
            LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(WRAP, WRAP);
            lp.rightMargin = a.dp(5);
            row.addView(chip, lp);
        }
        android.widget.HorizontalScrollView scroll = new android.widget.HorizontalScrollView(a);
        scroll.setPadding(0, a.dp(6), 0, 0);
        scroll.addView(row);
        return scroll;
    }

    /** "6 Pokémon", counting each Pokémon once however many ways it can be found. */
    String count(List<Dex.Row> rows) {
        java.util.Set<Integer> ids = new java.util.HashSet<>();
        for (Dex.Row r : rows) ids.add(r.mon);
        return ids.size() + " Pokémon";
    }

    TextView dim(TextView t) { t.setAlpha(0.6f); return t; }
}
