package local.thor.mmochecklist;

import android.content.Context;
import android.graphics.Bitmap;
import android.graphics.BitmapFactory;
import android.graphics.Canvas;
import android.graphics.Paint;
import android.graphics.RectF;
import android.os.Handler;
import android.os.Looper;
import android.util.LruCache;
import android.view.GestureDetector;
import android.view.MotionEvent;
import android.view.ScaleGestureDetector;
import android.view.View;

import java.io.InputStream;
import java.util.ArrayList;
import java.util.HashSet;
import java.util.List;
import java.util.Set;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;

/**
 * Draws a guide's Atlas: a region's maps at their places in the world (or one indoor scene), with the guide's pins.
 * Drag to pan, pinch or double-tap to zoom, tap a pin or a map. Map images are decoded at a size that suits the zoom,
 * off the main thread, and kept in a cache by memory size, so a whole region fits on screen without running out.
 */
final class AtlasView extends View {
    interface Listener {
        void tappedPin(AtlasScreen.AMap m, AtlasScreen.Pin p);
        void tappedCluster(List<Placed> maps, List<AtlasScreen.Pin> pins);
        void tappedMap(AtlasScreen.AMap m);
    }

    static final class Placed { AtlasScreen.AMap m; float x, y; Placed(AtlasScreen.AMap m, float x, float y) { this.m = m; this.x = x; this.y = y; } }

    final Dex dex;
    String[] pics; // PokeMMO's picture files by number (atlas.json "pics"), named by content; null: <number>.webp
    final List<Placed> placed = new ArrayList<>();
    final Set<String> layers = new HashSet<>(); // the pin kinds shown
    Listener listener;
    AtlasScreen.AMap selected;
    boolean interior;
    AtlasScreen.AMap you; // Follow: the map you're on in the game, and your spot on it in the map's pixels
    float youX, youY;
    java.util.function.Consumer<Boolean> shown; // Follow: told when the Atlas comes on or off screen, null when it is gone
    float scale = 1, tx, ty, minScale = .02f;
    final float dp;

    // shortcut: 48 MB of decoded map images; a region at full zoom-out needs far less, raise it if maps flicker in and out
    final LruCache<String, Bitmap> cache = new LruCache<String, Bitmap>(48 * 1024 * 1024) {
        @Override protected int sizeOf(String k, Bitmap b) { return b.getByteCount(); }
    };
    final Set<String> loading = new HashSet<>();
    final ExecutorService decoder = Executors.newSingleThreadExecutor();
    final Handler main = new Handler(Looper.getMainLooper());
    final Paint image = new Paint(), fill = new Paint(Paint.ANTI_ALIAS_FLAG), text = new Paint(Paint.ANTI_ALIAS_FLAG), line = new Paint(Paint.ANTI_ALIAS_FLAG);
    final GestureDetector gestures;
    final ScaleGestureDetector pinch;

    AtlasView(Context c, Dex dex) {
        super(c);
        this.dex = dex;
        dp = c.getResources().getDisplayMetrics().density;
        text.setTextAlign(Paint.Align.CENTER);
        line.setStyle(Paint.Style.STROKE);
        gestures = new GestureDetector(c, new GestureDetector.SimpleOnGestureListener() {
            @Override public boolean onDown(MotionEvent e) { return true; }
            @Override public boolean onScroll(MotionEvent a, MotionEvent b, float dx, float dy) { tx -= dx; ty -= dy; invalidate(); return true; }
            @Override public boolean onSingleTapConfirmed(MotionEvent e) { tap(e.getX(), e.getY()); return true; }
            @Override public boolean onDoubleTap(MotionEvent e) { zoomBy(2, e.getX(), e.getY()); return true; }
        });
        pinch = new ScaleGestureDetector(c, new ScaleGestureDetector.SimpleOnScaleGestureListener() {
            @Override public boolean onScale(ScaleGestureDetector d) { zoomBy(d.getScaleFactor(), d.getFocusX(), d.getFocusY()); return true; }
        });
    }

    @Override public boolean onTouchEvent(MotionEvent e) {
        pinch.onTouchEvent(e);
        if (!pinch.isInProgress()) gestures.onTouchEvent(e);
        return true;
    }

    /** The zoom in the guide's terms: its page works in CSS pixels, about dp here, so its thresholds compare with this. */
    float gs() { return scale / dp; }

    void zoomBy(float f, float fx, float fy) {
        float s = Math.max(minScale, Math.min(4f * dp, scale * f));
        tx = fx - (fx - tx) * (s / scale);
        ty = fy - (fy - ty) * (s / scale);
        scale = s;
        invalidate();
    }

    /** Shows these maps, framing the selected one (and a point on it), or all of them. */
    void show(List<Placed> maps, AtlasScreen.AMap select, int[] point, boolean indoors) {
        placed.clear();
        placed.addAll(maps);
        selected = select;
        interior = indoors;
        if (getWidth() == 0) { post(() -> fit(point)); return; }
        fit(point);
    }

    void fit(int[] point) {
        if (placed.isEmpty() || getWidth() == 0) return;
        float l = Float.MAX_VALUE, t = Float.MAX_VALUE, r = -Float.MAX_VALUE, b = -Float.MAX_VALUE;
        for (Placed p : placed) { l = Math.min(l, p.x); t = Math.min(t, p.y); r = Math.max(r, p.x + p.m.w); b = Math.max(b, p.y + p.m.h); }
        float w = getWidth(), h = getHeight();
        minScale = Math.max(.012f * dp, Math.min(Math.min((w - 48 * dp) / (r - l), (h - 48 * dp) / (b - t)), (interior ? 2 : .8f) * dp));
        Placed at = null;
        if (selected != null) for (Placed p : placed) if (p.m == selected) at = p;
        float ratio = at != null ? Math.min(Math.min((w - 60 * dp) / at.m.w, (h - 60 * dp) / at.m.h), 1.45f * dp) : minScale;
        scale = point != null ? Math.min(2.5f * dp, Math.max(.85f * dp, ratio)) : Math.max(minScale, ratio);
        float cx, cy;
        if (point != null && at != null) { cx = at.x + point[0]; cy = at.y + point[1]; }
        else if (at != null) { cx = at.x + at.m.w / 2f; cy = at.y + at.m.h / 2f; }
        else { cx = (l + r) / 2; cy = (t + b) / 2; }
        tx = w / 2 - cx * scale;
        ty = h / 2 - cy * scale;
        invalidate();
    }

    @Override protected void onSizeChanged(int w, int h, int ow, int oh) { if (ow == 0) fit(null); }

    @Override protected void onDraw(Canvas c) {
        c.drawColor(0xFF1B1B22);
        image.setFilterBitmap(scale < 1); // pixel art stays sharp from 100% up
        int sample = 1;
        while (sample < 16 && scale * sample * 2 <= 1) sample *= 2; // decode at roughly the size it is drawn
        RectF dst = new RectF();
        for (Placed p : placed) {
            dst.set(tx + p.x * scale, ty + p.y * scale, tx + (p.x + p.m.w) * scale, ty + (p.y + p.m.h) * scale);
            if (dst.right < 0 || dst.bottom < 0 || dst.left > getWidth() || dst.top > getHeight()) continue;
            Bitmap b = bitmap(p.m.im, sample);
            if (b != null) c.drawBitmap(b, null, dst, image);
            else { fill.setColor(0xFF2C2C36); c.drawRect(dst, fill); }
        }
        if (selected != null && (!interior || placed.size() > 1)) for (Placed p : placed) if (p.m == selected) {
            line.setColor(MainActivity.ACCENT);
            line.setStrokeWidth(3 * dp);
            c.drawRect(tx + p.x * scale, ty + p.y * scale, tx + (p.x + p.m.w) * scale, ty + (p.y + p.m.h) * scale, line);
        }
        drawPins(c);
        drawLabels(c); // over the markers, so a map's name is never hidden under a circle
        drawYou(c);
    }

    /** Your spot, from Follow: a ring the guide's pins don't use. */
    void drawYou(Canvas c) {
        Placed at = placedOf(you);
        if (at == null) return;
        float x = tx + (at.x + youX) * scale, y = ty + (at.y + youY) * scale, r = Math.max(7 * dp, 8 * scale);
        fill.setColor(0xFFFF7043);
        c.drawCircle(x, y, r, fill);
        line.setColor(0xFFFFFFFF);
        line.setStrokeWidth(2.5f * dp);
        c.drawCircle(x, y, r, line);
    }

    Placed placedOf(AtlasScreen.AMap m) {
        if (m != null) for (Placed p : placed) if (p.m == m) return p;
        return null;
    }

    /** Moves your spot; the view slides only when the spot nears an edge, so a walk doesn't shake the map. */
    void setYou(AtlasScreen.AMap m, float x, float y) {
        you = m;
        youX = x;
        youY = y;
        Placed at = placedOf(m);
        if (at != null && getWidth() > 0) {
            float sx = tx + (at.x + x) * scale, sy = ty + (at.y + y) * scale, edge = 48 * dp;
            if (sx < edge || sy < edge || sx > getWidth() - edge || sy > getHeight() - edge) {
                tx = getWidth() / 2f - (at.x + x) * scale;
                ty = getHeight() / 2f - (at.y + y) * scale;
            }
        }
        invalidate();
    }

    @Override public void onVisibilityAggregated(boolean visible) {
        super.onVisibilityAggregated(visible);
        if (shown != null) shown.accept(visible);
    }

    /** Map names over the world, larger maps first, skipping any that would overlap (routes go when zoomed far out). */
    final List<Object[]> labels = new ArrayList<>(); // {RectF, AMap} as last drawn: a name label opens its map, as on the guide's page

    void drawLabels(Canvas c) {
        labels.clear();
        if (interior && placed.size() <= 1) return;
        text.setTextSize(12 * dp);
        List<RectF> taken = new ArrayList<>();
        Set<String> seen = new HashSet<>();
        List<Placed> order = new ArrayList<>(placed);
        order.sort((a, b) -> {
            int ra = a.m.name.startsWith("Route") ? 1 : 0, rb = b.m.name.startsWith("Route") ? 1 : 0;
            return ra != rb ? ra - rb : Integer.compare(b.m.w * b.m.h, a.m.w * a.m.h);
        });
        boolean far = gs() < .13f;
        for (Placed p : order) {
            String label = interior ? (p.m.roomLabel != null ? p.m.roomLabel : p.m.name) : p.m.title();
            if (p.m.roomLabel == null && ((interior && seen.contains(p.m.name)) || (far && (p.m.name.startsWith("Route ") || seen.contains(p.m.name))))) continue;
            float sx = tx + (p.x + p.m.w / 2f) * scale, sy = ty + (p.y + p.m.h / 2f) * scale;
            if (sx < 0 || sy < 0 || sx > getWidth() || sy > getHeight()) continue;
            float w = text.measureText(label) + 14 * dp, h = 20 * dp;
            RectF box = new RectF(sx - w / 2, sy - h / 2, sx + w / 2, sy + h / 2);
            boolean clash = false;
            for (RectF r : taken) if (RectF.intersects(r, box)) { clash = true; break; }
            if (clash) continue;
            taken.add(box);
            labels.add(new Object[]{box, p.m});
            seen.add(p.m.name);
            fill.setColor(0xE6F2EEDF);
            c.drawRoundRect(box, 6 * dp, 6 * dp, fill);
            text.setColor(0xFF2A2A2A);
            c.drawText(label, sx, sy + 4 * dp, text);
        }
    }

    /** Which pins show at this zoom, as the guide decides: far out only entrances, trainers from 26%; the selected map always. */
    boolean pinShows(Placed p, AtlasScreen.Pin pin) {
        if (!layers.contains(pin.k)) return false;
        if (interior || p.m == selected) return true;
        if (gs() < .125f && !pin.k.equals("warp")) return false;
        return !(pin.k.equals("trainer") && gs() < .26f);
    }

    /** Pins near each other on screen, merged into one marker as the guide does (entrances first). */
    static final class Group { float x, y; final List<Placed> maps = new ArrayList<>(); final List<AtlasScreen.Pin> pins = new ArrayList<>(); }

    final List<Group> groups = new ArrayList<>(); // as last drawn, for taps

    void group() {
        groups.clear();
        float r = 11 * dp, near = 25 * dp;
        List<Object[]> marks = new ArrayList<>();
        for (Placed p : placed) for (AtlasScreen.Pin pin : p.m.pins) {
            if (!pinShows(p, pin)) continue;
            float sx = tx + (p.x + pin.x) * scale, sy = ty + (p.y + pin.y) * scale;
            if (sx < -r || sy < -r || sx > getWidth() + r || sy > getHeight() + r) continue;
            marks.add(new Object[]{p, pin, sx, sy});
        }
        marks.sort((x, y) -> Integer.compare(rank((AtlasScreen.Pin) x[1]), rank((AtlasScreen.Pin) y[1])));
        for (Object[] m : marks) {
            float sx = (float) m[2], sy = (float) m[3];
            Group into = null;
            for (Group g : groups) if (Math.hypot(g.x - sx, g.y - sy) < near) { into = g; break; }
            if (into == null) { into = new Group(); into.x = sx; into.y = sy; groups.add(into); }
            into.maps.add((Placed) m[0]);
            into.pins.add((AtlasScreen.Pin) m[1]);
        }
    }

    static int rank(AtlasScreen.Pin p) { return "Dive location".equals(p.d) || "Surfacing point".equals(p.d) ? 0 : p.k.equals("warp") ? 1 : 2; }

    void drawPins(Canvas c) {
        group();
        float r = 11 * dp;
        for (Group g : groups) {
            AtlasScreen.Pin first = g.pins.get(0);
            boolean cluster = g.pins.size() > 1;
            int color = cluster ? 0xFFFFFFFF : AtlasScreen.pinColor(first.k); // the guide's dark theme: a dark disc, its border and glyph in the kind's colour
            fill.setColor(cluster ? 0xFF294A38 : 0xFF23272D);
            c.drawCircle(g.x, g.y, r, fill);
            line.setColor(cluster ? 0xFFFBF8ED : color);
            line.setStrokeWidth(1.5f * dp);
            c.drawCircle(g.x, g.y, r, line);
            text.setColor(color);
            text.setTextSize((cluster ? 11 : 13) * dp);
            String label = cluster ? (first.k.equals("warp") ? "↗" + g.pins.size() : String.valueOf(g.pins.size())) : AtlasScreen.glyph(first.k);
            c.drawText(label, g.x, g.y + 4 * dp, text);
        }
    }

    void tap(float x, float y) {
        Group best = null;
        float bestD = 18 * dp;
        for (Group g : groups) { float d = (float) Math.hypot(g.x - x, g.y - y); if (d < bestD) { bestD = d; best = g; } }
        if (best != null && listener != null) {
            if (best.pins.size() == 1) listener.tappedPin(best.maps.get(0).m, best.pins.get(0));
            else listener.tappedCluster(best.maps, best.pins);
            return;
        }
        for (Object[] l : labels) if (((RectF) l[0]).contains(x, y)) { if (listener != null) listener.tappedMap((AtlasScreen.AMap) l[1]); return; }
        float wx = (x - tx) / scale, wy = (y - ty) / scale;
        for (int i = placed.size() - 1; i >= 0; i--) {
            Placed p = placed.get(i);
            if (wx >= p.x && wy >= p.y && wx < p.x + p.m.w && wy < p.y + p.m.h) { if (listener != null) listener.tappedMap(p.m); return; }
        }
    }

    Bitmap bitmap(int im, int sample) {
        String key = im + "/" + sample;
        Bitmap b = cache.get(key);
        if (b != null) return b;
        for (int s = 1; s <= 16; s *= 2) { Bitmap other = cache.get(im + "/" + s); if (other != null) b = other; } // any size while the right one loads
        if (loading.add(key)) decoder.execute(() -> {
            Bitmap got = null;
            try (InputStream in = dex.assets.open("atlas/" + (pics != null && im < pics.length ? pics[im] : String.valueOf(im)) + ".webp")) {
                BitmapFactory.Options o = new BitmapFactory.Options();
                o.inSampleSize = sample;
                o.inPreferredConfig = Bitmap.Config.RGB_565; // the maps are opaque: half the memory
                got = BitmapFactory.decodeStream(in, null, o);
            } catch (Exception e) {
                // a missing image shows as a grey block
            }
            Bitmap done = got;
            main.post(() -> {
                loading.remove(key);
                if (done != null) { cache.put(key, done); invalidate(); }
            });
        });
        return b;
    }

    @Override protected void onDetachedFromWindow() { super.onDetachedFromWindow(); decoder.shutdownNow(); if (shown != null) shown.accept(null); }
}
