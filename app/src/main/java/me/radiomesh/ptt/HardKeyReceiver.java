/*
 * Radiomesh PTT — GPLv3 or later, see LICENSE.
 */

package me.radiomesh.ptt;

import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;
import android.util.Log;

import me.radiomesh.ptt.service.PttService;

/**
 * Hardware PTT keys delivered as broadcasts, so they work with the screen off or the app in the
 * background (key events only reach the app while it's on screen).
 *
 * <ul>
 * <li>Samsung XCover key, unmanaged: Settings → Advanced features → XCover key → control with
 *     this app. Samsung sends {@code com.samsung.android.knox.intent.action.HARD_KEY_REPORT} with
 *     the key code (XCover key 1015, Top key 1079) and report type 1 = press, 2 = release.</li>
 * <li>{@link Managed}: press/release intents set up in Knox Service Plugin's key mapping (or any
 *     tool holding Samsung's custom-setting permission).</li>
 * </ul>
 */
public class HardKeyReceiver extends BroadcastReceiver {
    private static final String TAG = "PttHardKey";

    static final String SAMSUNG_REPORT = "com.samsung.android.knox.intent.action.HARD_KEY_REPORT";
    static final String EXTRA_KEY_CODE = "com.samsung.android.knox.intent.extra.KEY_CODE";
    static final String EXTRA_REPORT_TYPE = "com.samsung.android.knox.intent.extra.KEY_REPORT_TYPE";
    static final String EXTRA_REPORT_TYPE_NEW = "com.samsung.android.knox.intent.extra.KEY_REPORT_TYPE_NEW";
    /** Samsung XCover (side PTT) key. */
    public static final int KEYCODE_XCOVER = 1015;

    @Override
    public void onReceive(Context context, Intent intent) {
        if (intent == null || !SAMSUNG_REPORT.equals(intent.getAction())) return;
        int code = intent.getIntExtra(EXTRA_KEY_CODE, -1);
        int type = intent.getIntExtra(EXTRA_REPORT_TYPE, intent.getIntExtra(EXTRA_REPORT_TYPE_NEW, -1));
        int talkKey = Prefs.integer(context, Prefs.TALK_KEY, -1);
        // The user mapped this key to the app on purpose; the XCover key is the PTT key, and
        // any other key (e.g. Top key 1079) counts only if it's the chosen talk key.
        if (code != KEYCODE_XCOVER && code != talkKey) {
            Log.i(TAG, "Ignoring Samsung hard key " + code);
            return;
        }
        if (type == 1) deliver(true);
        else if (type == 2) deliver(false);
    }

    static void deliver(boolean down) {
        PttService s = PttService.running();
        if (s == null) {
            Log.i(TAG, "PTT key " + (down ? "pressed" : "released") + " but the service isn't running");
            return;
        }
        s.hardKey(down);
    }

    /** Custom press/release intents from Samsung Knox Service Plugin key mapping. */
    public static class Managed extends BroadcastReceiver {
        public static final String PRESS = "me.radiomesh.ptt.action.PTT_PRESS";
        public static final String RELEASE = "me.radiomesh.ptt.action.PTT_RELEASE";
        static final String KNOX_PRESS = "com.samsung.android.knox.intent.action.PTT_PRESS";
        static final String KNOX_RELEASE = "com.samsung.android.knox.intent.action.PTT_RELEASE";

        @Override
        public void onReceive(Context context, Intent intent) {
            String a = intent == null ? null : intent.getAction();
            if (PRESS.equals(a) || KNOX_PRESS.equals(a)) deliver(true);
            else if (RELEASE.equals(a) || KNOX_RELEASE.equals(a)) deliver(false);
        }
    }
}
