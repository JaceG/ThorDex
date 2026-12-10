package local.thor.mmochecklist;

import android.content.Context;
import android.text.Editable;
import android.text.InputType;
import android.text.TextWatcher;
import android.view.Gravity;
import android.view.View;
import android.view.ViewGroup;
import android.view.inputmethod.EditorInfo;
import android.widget.Button;
import android.widget.EditText;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.Switch;
import android.widget.TextView;

/** The Filters tab. One set of filters, shared by the map and the Pokédex. */
final class FiltersScreen {
    static final int MATCH = ViewGroup.LayoutParams.MATCH_PARENT, WRAP = ViewGroup.LayoutParams.WRAP_CONTENT;

    final Base a;
    final LinearLayout root;
    final EditText name;
    final LinearLayout body;

    FiltersScreen(Base a) {
        this.a = a;
        root = a.vbox();

        LinearLayout bar = a.hbox();
        bar.setGravity(Gravity.CENTER_VERTICAL);
        bar.setPadding(a.dp(16), a.dp(6), a.dp(8), a.dp(6));
        bar.setBackgroundColor(MainActivity.BAR);
        name = new EditText(a);
        name.setHint("Search by name");
        name.setSingleLine();
        name.setInputType(InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_FLAG_NO_SUGGESTIONS);
        // landscape keyboards otherwise go full-screen and hide the app
        name.setImeOptions(EditorInfo.IME_FLAG_NO_EXTRACT_UI | EditorInfo.IME_ACTION_DONE);
        name.addTextChangedListener(new TextWatcher() {
            public void beforeTextChanged(CharSequence s, int i, int j, int k) { }
            public void onTextChanged(CharSequence s, int i, int j, int k) { }
            public void afterTextChanged(Editable s) {
                if (s.toString().equals(a.filters.name)) return;
                a.filters.name = s.toString();
                a.filtersChanged();
            }
        });
        bar.addView(name, new LinearLayout.LayoutParams(0, WRAP, 1));
        Button clear = a.button("Clear all");
        clear.setOnClickListener(v -> { a.filters.clear(); a.filtersChanged(); refresh(); });
        bar.addView(clear);
        root.addView(bar);

        ScrollView scroll = new ScrollView(a);
        body = a.vbox();
        body.setPadding(a.dp(12), a.dp(6), a.dp(12), a.dp(12));
        scroll.addView(body);
        root.addView(scroll, new LinearLayout.LayoutParams(MATCH, 0, 1));
        refresh();
    }

    /** Redraws every chip from the filters, for when they changed somewhere else. */
    void refresh() {
        if (!name.getText().toString().equals(a.filters.name)) name.setText(a.filters.name);
        body.removeAllViews();

        LinearLayout legend = a.hbox();
        legend.setGravity(Gravity.CENTER_VERTICAL);
        legend.addView(dim(a.label("Tap a chip:  ", 13, false, 0)));
        legend.addView(a.chip("off", Filters.OFF));
        legend.addView(dim(a.label("  →  ", 13, false, 0)));
        legend.addView(a.chip("show only", Filters.ONLY));
        legend.addView(dim(a.label("  →  ", 13, false, 0)));
        legend.addView(a.chip("hide", Filters.HIDE));
        legend.addView(dim(a.label("  →  off", 13, false, 0)));
        body.addView(legend);

        LinearLayout columns = a.hbox();
        LinearLayout left = a.vbox(), right = a.vbox();
        LinearLayout.LayoutParams half = new LinearLayout.LayoutParams(0, WRAP, 1);
        half.rightMargin = a.dp(12);
        columns.addView(left, half);
        columns.addView(right, new LinearLayout.LayoutParams(0, WRAP, 1));
        body.addView(columns);

        group(left, a.filters.type, null);
        group(left, a.filters.rarity, null);
        group(left, a.filters.ev, null);
        if (!a.hasTab("map")) { rightColumn(right); return; } // the marker switch is for the map
        Switch markers = new Switch(a);
        markers.setText("City and POI markers");
        markers.setTextSize(16);
        markers.setChecked(a.filters.markers);
        markers.setPadding(0, a.dp(14), 0, 0);
        markers.setOnCheckedChangeListener((v, on) -> { a.filters.markers = on; a.filtersChanged(); });
        left.addView(markers);
        rightColumn(right);
    }

    void rightColumn(LinearLayout right) {
        group(right, a.filters.method, null);
        Button now = null;
        if (Base.game.builtIn()) { // Now reads PokeMMO's game clock
            now = a.button("Now");
            now.setOnClickListener(v -> { a.filters.now(System.currentTimeMillis()); a.filtersChanged(); refresh(); });
        }
        group(right, a.filters.time, now);
        group(right, a.filters.season, null);
    }

    void group(LinearLayout column, Filters.Group g, View extra) {
        if (!g.enabled) return;
        LinearLayout head = a.hbox();
        head.setGravity(Gravity.CENTER_VERTICAL);
        TextView title = a.label(g.label.toUpperCase(java.util.Locale.US), 15, true, 10);
        title.setTextColor(MainActivity.ACCENT);
        head.addView(title, new LinearLayout.LayoutParams(0, WRAP, 1));
        if (extra != null) head.addView(extra);
        column.addView(head);
        Flow flow = new Flow(a, a.dp(5));
        for (String value : g.values) {
            TextView chip = a.chip(value, g.get(value));
            chip.setOnClickListener(v -> {
                g.cycle(value);
                a.styleChip(chip, g.get(value));
                a.filtersChanged();
            });
            flow.addView(chip);
        }
        column.addView(flow);
    }

    TextView dim(TextView t) { t.setAlpha(0.6f); return t; }

    /** Lays children out left to right, wrapping to a new line when the row is full. */
    static final class Flow extends ViewGroup {
        final int gap;

        Flow(Context c, int gap) { super(c); this.gap = gap; }

        @Override protected void onMeasure(int widthSpec, int heightSpec) {
            int width = MeasureSpec.getSize(widthSpec), x = 0, y = 0, rowHeight = 0;
            for (int i = 0; i < getChildCount(); i++) {
                View child = getChildAt(i);
                child.measure(MeasureSpec.makeMeasureSpec(width, MeasureSpec.AT_MOST), MeasureSpec.UNSPECIFIED);
                if (x > 0 && x + child.getMeasuredWidth() > width) { x = 0; y += rowHeight + gap; rowHeight = 0; }
                x += child.getMeasuredWidth() + gap;
                rowHeight = Math.max(rowHeight, child.getMeasuredHeight());
            }
            setMeasuredDimension(width, y + rowHeight);
        }

        @Override protected void onLayout(boolean changed, int l, int t, int r, int b) {
            int width = r - l, x = 0, y = 0, rowHeight = 0;
            for (int i = 0; i < getChildCount(); i++) {
                View child = getChildAt(i);
                if (x > 0 && x + child.getMeasuredWidth() > width) { x = 0; y += rowHeight + gap; rowHeight = 0; }
                child.layout(x, y, x + child.getMeasuredWidth(), y + child.getMeasuredHeight());
                x += child.getMeasuredWidth() + gap;
                rowHeight = Math.max(rowHeight, child.getMeasuredHeight());
            }
        }
    }
}
