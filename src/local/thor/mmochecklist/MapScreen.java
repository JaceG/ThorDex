package local.thor.mmochecklist;

import android.view.Gravity;
import android.view.View;
import android.view.ViewGroup;
import android.widget.BaseAdapter;
import android.widget.Button;
import android.widget.ImageView;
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
    List<Dex.Shape> shapes = new ArrayList<>();
    Dex.Mon spot; // the Pokémon whose places are lit up after "Show on map", or null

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
        body.addView(map, new LinearLayout.LayoutParams(0, MATCH, 1));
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
        map.setMap(dex.mapImage(m), m.width, m.height, shapes, dex.markers(m.id));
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
        List<Dex.Row> rows = dex.rowsAt(selected.locKey, a.filters);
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
        panel.addView(dim(a.label("Morning · Day · Night", 13, false, 6)));
        ListView list = new ListView(a);
        list.setDivider(new android.graphics.drawable.ColorDrawable(0x00000000)); // a gap between the tiles
        list.setDividerHeight(a.dp(5));
        list.setAdapter(new BaseAdapter() {
            public int getCount() { return rows.size(); }
            public Object getItem(int i) { return rows.get(i); }
            public long getItemId(int i) { return i; }
            public View getView(int i, View reuse, ViewGroup parent) {
                LinearLayout box = (LinearLayout) reuse;
                if (box == null) {
                    box = a.hbox();
                    box.setGravity(Gravity.CENTER_VERTICAL);
                    box.setPadding(a.dp(6), a.dp(6), a.dp(6), a.dp(6));
                    box.setBackground(a.rounded(DexScreen.TILE, 4)); // the same tile as in the Pokédex list
                    ImageView img = new ImageView(a);
                    box.addView(img, new LinearLayout.LayoutParams(a.dp(36), a.dp(36)));
                    LinearLayout text = a.vbox();
                    text.setPadding(a.dp(8), 0, 0, 0);
                    TextView name = a.label("", 15, true, 0);
                    name.setTextColor(DexScreen.WHITE);
                    TextView how = dim(a.label("", 13, false, 0));
                    TextView chance = a.label("", 13, false, 0);
                    chance.setTextColor(MainActivity.TEAL);
                    text.addView(name);
                    text.addView(how);
                    text.addView(chance);
                    box.addView(text, new LinearLayout.LayoutParams(0, WRAP, 1));
                    box.setTag(new Object[]{img, name, how, chance});
                }
                Object[] t = (Object[]) box.getTag();
                Dex.Row r = rows.get(i);
                Dex.Mon m = dex.mon(r.mon);
                ((ImageView) t[0]).setImageBitmap(dex.sprite(m));
                ((TextView) t[1]).setText(m.name);
                ((TextView) t[2]).setText(DexScreen.how(r, a.filters));
                ((TextView) t[3]).setText(r.morning + " · " + r.day + " · " + r.night);
                return box;
            }
        });
        // tapping a Pokémon opens its entry at this place
        list.setOnItemClickListener((p, v, pos, id) -> a.openEntry(dex.mon(rows.get(pos).mon), selected.locKey));
        panel.addView(list, new LinearLayout.LayoutParams(MATCH, 0, 1));
    }

    /** "6 Pokémon", counting each Pokémon once however many ways it can be found. */
    String count(List<Dex.Row> rows) {
        java.util.Set<Integer> ids = new java.util.HashSet<>();
        for (Dex.Row r : rows) ids.add(r.mon);
        return ids.size() + " Pokémon";
    }

    TextView dim(TextView t) { t.setAlpha(0.6f); return t; }
}
