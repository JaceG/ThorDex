package local.thor.mmochecklist;

import android.content.Context;
import android.os.Handler;
import android.os.Looper;
import android.os.VibrationEffect;
import android.os.Vibrator;

import java.io.FileOutputStream;

/**
 * The item finder: the AYN Thor's stick lights pulse faster and redder as you near a hidden item you haven't picked up
 * on the map you're on (from Follow), and stay solid red with one buzz when you stand next to it. In Gen 1 to 3 you
 * pick one up by facing it and pressing A.
 *
 * The lights are the sn3112 chips AYN's settings drive: /sys/class/sn3112{l,r}/led/enable and brightness, written as
 * "zone-red:green:blue" (measured on the Thor, 2026-12-07). They can't be read back, so the colour put back afterwards
 * is the one AYN's settings keep (joystick_led_light_picker_color scaled by led_light_brightness_percent: Jace's blue at
 * 14% is "1-0:0:35"). The files are world-writable on the Thor and SELinux lets an app write them only because it is
 * permissive; if a firmware update stops that, the finder still buzzes.
 */
public final class ItemFinder implements Runnable {
    static final String[] STICKS = {"/sys/class/sn3112l/led/", "/sys/class/sn3112r/led/"};

    final Context c;
    final Handler main = new Handler(Looper.getMainLooper());
    final int[][] own; // each stick's own colour, from AYN's settings
    volatile int steps = -1; // to the nearest hidden item; -1 for none on this map
    volatile boolean running = true;
    boolean lights = true; // false once a write fails: then only the buzz
    AtlasScreen.Pin buzzed; // the item it last buzzed for, so standing still doesn't buzz again

    ItemFinder(Context c) {
        this.c = c;
        own = ownColours(c);
        Thread t = new Thread(this, "ItemFinder");
        t.setDaemon(true);
        t.start();
    }

    /** The hidden items on this map not yet picked up, nearest first: steps away, or -1. Buzzes once next to one. */
    AtlasScreen.Pin update(AtlasScreen.AMap m, int px, int py, byte[] flags) {
        AtlasScreen.Pin best = null;
        int bestSteps = Integer.MAX_VALUE;
        for (AtlasScreen.Pin p : m.pins) {
            if (!p.hidden || p.flag >= 0 && picked(flags, p.flag)) continue;
            int s = Math.abs(p.x - px) / 16 + Math.abs(p.y - py) / 16;
            if (s < bestSteps) { bestSteps = s; best = p; }
        }
        steps = best == null ? -1 : bestSteps;
        if (best != null && bestSteps <= 1 && best != buzzed) {
            buzzed = best;
            try {
                Vibrator v = (Vibrator) c.getSystemService(Context.VIBRATOR_SERVICE);
                if (v != null) v.vibrate(VibrationEffect.createOneShot(80, VibrationEffect.DEFAULT_AMPLITUDE));
            } catch (RuntimeException e) {
                android.util.Log.w("ThorDex", "item finder: no buzz", e); // the lights still show it
            }
        }
        if (best == null || bestSteps > 1) buzzed = null;
        return best;
    }

    /** Set flags mean picked up: byte n / 8, bit n % 8, in every engine's flag array. No flags read yet: not picked. */
    public static boolean picked(byte[] flags, int n) { return flags != null && n / 8 < flags.length && (flags[n / 8] >> (n % 8) & 1) != 0; }

    void stop() { running = false; }

    @Override public void run() {
        long t0 = System.currentTimeMillis();
        String[] last = new String[2]; // a colour already on a stick isn't written again (hidden, or nothing near)
        while (running) {
            int s = steps;
            float[] rgb;
            if (s < 0) rgb = null; // nothing on this map: the sticks keep their own colour
            else {
                // far (10+ steps): the stick's colour, a slow breath; near: redder and quicker; next to it: solid red
                float near = Math.max(0, Math.min(1, (10 - s) / 9f));
                float period = s <= 1 ? 0 : 1600 - 1300 * near; // ms
                float level = period == 0 ? 1 : 0.25f + 0.75f * (0.5f + 0.5f * (float) Math.cos(2 * Math.PI * ((System.currentTimeMillis() - t0) % (long) period) / period));
                rgb = new float[]{near, level};
            }
            for (int i = 0; i < 2 && lights; i++) {
                int[] base = own[i];
                String v;
                if (rgb == null) v = colour(base[0], base[1], base[2]);
                else {
                    float near = rgb[0], level = rgb[1];
                    int full = Math.max(80, Math.max(base[0], Math.max(base[1], base[2]))); // at least a visible red
                    v = colour(Math.round(level * ((1 - near) * base[0] + near * full)),
                            Math.round(level * (1 - near) * base[1]), Math.round(level * (1 - near) * base[2]));
                }
                if (!v.equals(last[i])) { lights = write(STICKS[i] + "brightness", v); last[i] = v; }
            }
            try { Thread.sleep(40); } catch (InterruptedException e) { break; }
        }
        // back to the sticks' own colour
        for (int i = 0; i < 2; i++) write(STICKS[i] + "brightness", colour(own[i][0], own[i][1], own[i][2]));
    }

    static String colour(int r, int g, int b) { return "1-" + r + ":" + g + ":" + b; }

    static boolean write(String path, String value) {
        try (FileOutputStream o = new FileOutputStream(path)) {
            o.write(value.getBytes());
            return true;
        } catch (Exception e) {
            return false;
        }
    }

    /** Each stick's colour as AYN's settings keep it ("#aarrggbb,#aarrggbb", and a 0 to 1 brightness). Blue at 14% if
     *  the settings can't be read. */
    static int[][] ownColours(Context c) {
        int[][] out = {{0, 0, 35}, {0, 0, 35}};
        try {
            android.content.ContentResolver cr = c.getContentResolver();
            String picked = android.provider.Settings.System.getString(cr, "joystick_led_light_picker_color");
            String pct = android.provider.Settings.System.getString(cr, "led_light_brightness_percent");
            float k = pct == null ? 0.14f : Float.parseFloat(pct);
            String[] each = picked == null ? new String[0] : picked.split(",");
            for (int i = 0; i < 2 && i < each.length; i++) {
                long argb = Long.parseLong(each[i].trim().replace("#", ""), 16);
                // truncated as AYN's settings do: blue at 14% is 35 (255 x 0.14 = 35.7), the value they write
                out[i] = new int[]{(int) ((argb >> 16 & 255) * k), (int) ((argb >> 8 & 255) * k), (int) ((argb & 255) * k)};
            }
        } catch (Exception e) {
            // keep blue at 14%, the Thor's own look as Jace has it
        }
        return out;
    }
}
