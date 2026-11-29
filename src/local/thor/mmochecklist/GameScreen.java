package local.thor.mmochecklist;

import android.app.AppOpsManager;
import android.app.usage.UsageEvents;
import android.app.usage.UsageStatsManager;
import android.content.ComponentName;
import android.content.Context;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.content.pm.ResolveInfo;
import android.net.Uri;
import android.os.Build;
import android.os.Process;

import java.util.List;

/**
 * Which of an emulator's screens to bring over in Swap screens. A frontend (RetroHrai, ES-DE...) starts the game in
 * the emulator's game screen, so the emulator's own launcher entry finds that game only on the screen it is already
 * on; asked for on the other screen, Android opens the emulator's menu in a new task instead (tested on the Thor
 * with My OldBoy!, 2026-11-29). Asking for the game screen itself moves the running game across.
 */
final class GameScreen {
    private GameScreen() { }

    /** The intent that brings an emulator's running game forward, or null to use its launcher entry. */
    static Intent forApp(Context c, String pkg) {
        ComponentName screen = hasUsageAccess(c) ? lastOpen(c, pkg) : null;
        String how = "usage access";
        if (screen == null) { screen = opensGames(c, pkg); how = "the emulator's game-file screen"; }
        android.util.Log.i("ThorDex", "Swap screens: " + pkg + " -> " + (screen == null ? "launcher entry" : screen.getClassName() + " (" + how + ")"));
        if (screen == null) return null;
        return new Intent().setComponent(screen).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK | Intent.FLAG_ACTIVITY_RESET_TASK_IF_NEEDED);
    }

    /** Usage access: granted by the person in Android's settings, so ThorDex can see which screen of an app was last open. */
    static boolean hasUsageAccess(Context c) {
        AppOpsManager ops = (AppOpsManager) c.getSystemService(Context.APP_OPS_SERVICE);
        int mode = Build.VERSION.SDK_INT >= 29
                ? ops.unsafeCheckOpNoThrow(AppOpsManager.OPSTR_GET_USAGE_STATS, Process.myUid(), c.getPackageName())
                : ops.checkOpNoThrow(AppOpsManager.OPSTR_GET_USAGE_STATS, Process.myUid(), c.getPackageName());
        return mode == AppOpsManager.MODE_ALLOWED;
    }

    /** The screen of this app that was last in front, from the last day of usage events. */
    static ComponentName lastOpen(Context c, String pkg) {
        UsageStatsManager usage = (UsageStatsManager) c.getSystemService(Context.USAGE_STATS_SERVICE);
        long now = System.currentTimeMillis();
        UsageEvents events = usage.queryEvents(now - 24 * 60 * 60 * 1000L, now);
        UsageEvents.Event e = new UsageEvents.Event();
        String last = null;
        while (events.hasNextEvent()) {
            events.getNextEvent(e);
            // MOVE_TO_FOREGROUND is ACTIVITY_RESUMED on API 29+, the same value
            if (e.getEventType() == UsageEvents.Event.MOVE_TO_FOREGROUND && pkg.equals(e.getPackageName())) last = e.getClassName();
        }
        return last == null ? null : new ComponentName(pkg, last);
    }

    /** Without usage access: the emulator's screen that opens game files, if it has exactly one besides its menu. */
    static ComponentName opensGames(Context c, String pkg) {
        PackageManager pm = c.getPackageManager();
        Intent launcher = pm.getLaunchIntentForPackage(pkg);
        String menu = launcher == null || launcher.getComponent() == null ? null : launcher.getComponent().getClassName();
        ComponentName found = null;
        for (String scheme : new String[]{"content", "file"}) {
            Intent probe = new Intent(Intent.ACTION_VIEW).setPackage(pkg).setDataAndType(Uri.parse(scheme + "://game"), "*/*");
            List<ResolveInfo> hits = pm.queryIntentActivities(probe, 0);
            for (ResolveInfo r : hits) {
                if (r.activityInfo.name.equals(menu)) continue;
                ComponentName cn = new ComponentName(pkg, r.activityInfo.name);
                if (found != null && !found.equals(cn)) return null; // more than one: can't tell which holds the game
                found = cn;
            }
        }
        return found;
    }
}
