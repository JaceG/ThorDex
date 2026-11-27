package local.thor.mmochecklist;

import android.content.Context;
import android.graphics.Bitmap;
import android.graphics.Canvas;
import android.graphics.Matrix;
import android.graphics.Paint;
import android.graphics.Path;
import android.graphics.RectF;
import android.graphics.Typeface;
import android.view.GestureDetector;
import android.view.MotionEvent;
import android.view.ScaleGestureDetector;
import android.view.View;

import java.util.ArrayList;
import java.util.List;
import java.util.Set;

/** A region map you can drag, pinch and tap. Draws the image, the places on it, and the city markers. */
final class MapView extends View {
    interface Listener { void onTap(Dex.Shape shape); } // null when empty map was tapped

    static final float MAX_ZOOM = 8; // times the size that fits the whole map on screen

    private final float dp;
    private final Matrix matrix = new Matrix(), inverse = new Matrix();
    private final Paint bitmapPaint = new Paint(Paint.FILTER_BITMAP_FLAG);
    private final Paint fill = new Paint(Paint.ANTI_ALIAS_FLAG), stroke = new Paint(Paint.ANTI_ALIAS_FLAG);
    private final Paint text = new Paint(Paint.ANTI_ALIAS_FLAG), pill = new Paint(Paint.ANTI_ALIAS_FLAG);
    private final ScaleGestureDetector pinch;
    private final GestureDetector gestures;
    private final List<Path> paths = new ArrayList<>();
    private final float[] pt = new float[2];

    private Bitmap image;
    private int mapWidth, mapHeight;
    private List<Dex.Shape> shapes = new ArrayList<>();
    private List<Dex.Marker> markers = new ArrayList<>();
    private Set<String> lit; // places to light up, or null when no filter is narrowing things
    private Dex.Shape selected;
    private boolean showMarkers = true;
    private float fit = 1;
    private float[] pendingCentre; // a jump asked for before the view had a size
    Listener listener;

    MapView(Context c) {
        super(c);
        dp = c.getResources().getDisplayMetrics().density;
        stroke.setStyle(Paint.Style.STROKE);
        text.setColor(0xFFFFFFFF);
        text.setTypeface(Typeface.DEFAULT_BOLD);
        text.setTextSize(11 * c.getResources().getDisplayMetrics().scaledDensity);
        pinch = new ScaleGestureDetector(c, new ScaleGestureDetector.SimpleOnScaleGestureListener() {
            @Override public boolean onScale(ScaleGestureDetector d) {
                zoomBy(d.getScaleFactor(), d.getFocusX(), d.getFocusY());
                return true;
            }
        });
        gestures = new GestureDetector(c, new GestureDetector.SimpleOnGestureListener() {
            @Override public boolean onDown(MotionEvent e) { return true; }
            @Override public boolean onScroll(MotionEvent a, MotionEvent b, float dx, float dy) {
                panBy(-dx, -dy);
                return true;
            }
            @Override public boolean onSingleTapUp(MotionEvent e) {
                if (listener != null) listener.onTap(shapeAt(e.getX(), e.getY()));
                return true;
            }
        });
    }

    void setMap(Bitmap image, int width, int height, List<Dex.Shape> shapes, List<Dex.Marker> markers) {
        this.image = image;
        // shapes are in the map's own coordinates, which is the image's size as the site states it
        mapWidth = width;
        mapHeight = height;
        this.shapes = shapes;
        this.markers = markers;
        selected = null;
        paths.clear();
        for (Dex.Shape s : shapes) {
            Path p = new Path();
            p.moveTo(s.xs[0], s.ys[0]);
            for (int i = 1; i < s.xs.length; i++) p.lineTo(s.xs[i], s.ys[i]);
            p.close();
            paths.add(p);
        }
        fitToView();
    }

    void setLit(Set<String> places) { lit = places; invalidate(); }

    void setSelected(Dex.Shape s) { selected = s; invalidate(); }

    void setShowMarkers(boolean on) { showMarkers = on; invalidate(); }

    @Override protected void onSizeChanged(int w, int h, int ow, int oh) {
        fitToView();
        if (pendingCentre != null) { centreOn(pendingCentre[0], pendingCentre[1]); pendingCentre = null; }
    }

    /** Jumps to a point on the map, zoomed in enough to see what is around it. */
    void centreOn(float mapX, float mapY) {
        if (getWidth() == 0) { pendingCentre = new float[]{mapX, mapY}; return; }
        float target = Math.min(fit * MAX_ZOOM, Math.max(scale(), fit * 2.2f));
        matrix.setScale(target, target);
        matrix.postTranslate(getWidth() / 2f - mapX * target, getHeight() / 2f - mapY * target);
        keepOnScreen();
    }

    void centreOn(Dex.Shape s) { centreOn(centreX(s), centreY(s)); }

    /** Zooms out until the whole map is in view. */
    void showAll() {
        if (getWidth() == 0) return;
        matrix.setScale(fit, fit);
        keepOnScreen();
    }

    private void fitToView() {
        if (mapWidth == 0 || getWidth() == 0) return;
        fit = Math.min(getWidth() / (float) mapWidth, getHeight() / (float) mapHeight);
        // start filling the view (the sides are a drag away); pinching out goes as far as the whole map
        float start = Math.max(getWidth() / (float) mapWidth, getHeight() / (float) mapHeight);
        matrix.setScale(start, start);
        matrix.postTranslate((getWidth() - mapWidth * start) / 2, (getHeight() - mapHeight * start) / 2);
        invalidate();
    }

    private float scale() { return matrix.mapRadius(1); }

    /** Also what the shoulder buttons will call in big-screen mode. */
    void zoomBy(float factor, float focusX, float focusY) {
        float now = scale(), target = Math.max(fit, Math.min(fit * MAX_ZOOM, now * factor));
        matrix.postScale(target / now, target / now, focusX, focusY);
        keepOnScreen();
    }

    /** Also what the sticks will call in big-screen mode. */
    void panBy(float dx, float dy) {
        matrix.postTranslate(dx, dy);
        keepOnScreen();
    }

    /** The map may not be dragged off the view: centred when smaller than it, edge-to-edge when larger. */
    private void keepOnScreen() {
        RectF r = new RectF(0, 0, mapWidth, mapHeight);
        matrix.mapRect(r);
        float dx = r.width() <= getWidth() ? (getWidth() - r.width()) / 2 - r.left
                : r.left > 0 ? -r.left : r.right < getWidth() ? getWidth() - r.right : 0;
        float dy = r.height() <= getHeight() ? (getHeight() - r.height()) / 2 - r.top
                : r.top > 0 ? -r.top : r.bottom < getHeight() ? getHeight() - r.bottom : 0;
        matrix.postTranslate(dx, dy);
        invalidate();
    }

    /** The smallest shape under a point on the view, so a town inside a route can still be picked. */
    Dex.Shape shapeAt(float x, float y) {
        matrix.invert(inverse);
        pt[0] = x; pt[1] = y;
        inverse.mapPoints(pt);
        Dex.Shape best = null;
        float bestSize = Float.MAX_VALUE;
        for (Dex.Shape s : shapes) {
            if (!Dex.inside(s.xs, s.ys, pt[0], pt[1])) continue;
            float size = boundsSize(s);
            if (size < bestSize) { best = s; bestSize = size; }
        }
        return best;
    }

    private static float boundsSize(Dex.Shape s) {
        float minX = Float.MAX_VALUE, maxX = -Float.MAX_VALUE, minY = Float.MAX_VALUE, maxY = -Float.MAX_VALUE;
        for (int i = 0; i < s.xs.length; i++) {
            minX = Math.min(minX, s.xs[i]); maxX = Math.max(maxX, s.xs[i]);
            minY = Math.min(minY, s.ys[i]); maxY = Math.max(maxY, s.ys[i]);
        }
        return (maxX - minX) * (maxY - minY);
    }

    @Override public boolean onTouchEvent(MotionEvent e) {
        pinch.onTouchEvent(e);
        if (!pinch.isInProgress()) gestures.onTouchEvent(e);
        return true;
    }

    @Override protected void onDraw(Canvas c) {
        c.drawColor(0xFF1A1A22);
        if (image == null) return;
        float s = scale();
        c.save();
        c.concat(matrix);
        // the image is drawn at the size the site says the map is, whatever its file's pixel size
        c.drawBitmap(image, null, new RectF(0, 0, mapWidth, mapHeight), bitmapPaint);
        for (int i = 0; i < shapes.size(); i++) {
            Dex.Shape shape = shapes.get(i);
            boolean isSelected = shape == selected, isSwitch = shape.target != null;
            boolean isLit = lit != null && shape.locKey != null && lit.contains(shape.locKey);
            fill.setColor(isSelected ? 0x9900E5FF : isSwitch ? 0x40FFC107 : isLit ? 0x997C4DFF : lit != null ? 0x66000000 : 0x26000000);
            stroke.setColor(isSelected || isLit ? 0xF2FFFFFF : isSwitch ? 0xFFFFC107 : 0x99FFFFFF);
            stroke.setStrokeWidth((isSelected ? 2.5f : isLit || isSwitch ? 1.5f : 1f) * dp / s);
            c.drawPath(paths.get(i), fill);
            c.drawPath(paths.get(i), stroke);
        }
        c.restore();

        // labels are drawn at screen size so they stay readable at any zoom
        for (Dex.Shape shape : shapes) if (shape.target != null) label(c, shape.name + " ›", centreX(shape), centreY(shape), 0xE6B8860B);
        if (showMarkers) for (Dex.Marker m : markers) label(c, m.label, m.x, m.y, (MainActivity.BAR & 0x00FFFFFF) | 0xD9000000); // the bar colour, a little see-through
    }

    private void label(Canvas c, String s, float mapX, float mapY, int background) {
        pt[0] = mapX; pt[1] = mapY;
        matrix.mapPoints(pt);
        float w = text.measureText(s), h = text.getTextSize(), padX = 6 * dp, padY = 3 * dp;
        RectF box = new RectF(pt[0] - w / 2 - padX, pt[1] - h / 2 - padY, pt[0] + w / 2 + padX, pt[1] + h / 2 + padY);
        if (box.right < 0 || box.left > getWidth() || box.bottom < 0 || box.top > getHeight()) return;
        pill.setColor(background);
        c.drawRoundRect(box, box.height() / 2, box.height() / 2, pill);
        c.drawText(s, pt[0] - w / 2, pt[1] + h * 0.35f, text);
    }

    private static float centreX(Dex.Shape s) { float t = 0; for (float x : s.xs) t += x; return t / s.xs.length; }

    private static float centreY(Dex.Shape s) { float t = 0; for (float y : s.ys) t += y; return t / s.ys.length; }
}
