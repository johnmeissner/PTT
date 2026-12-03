/*
 * Radiomesh PTT — GPLv3 or later, see LICENSE.
 */

package me.radiomesh.ptt.alerts;

import android.content.Context;
import android.os.Bundle;
import android.os.Parcelable;
import android.text.TextUtils;

import java.util.ArrayList;
import java.util.List;

import me.radiomesh.ptt.R;
import me.radiomesh.ptt.managed.ManagedConfig;

/** A preset message button on the Alerts tab (from MDM {@code alert_buttons}, or defaults). */
public final class AlertButton {
    public static final String KEY_BUTTONS = "alert_buttons";
    /** Target meaning "the talkgroup you're on". */
    public static final String TARGET_CURRENT = "";
    /** Target meaning "every channel on the server" (root channel tree). */
    public static final String TARGET_ALL = "all";

    public final String label;
    public final String text;
    public final AlertMessage.Level level;
    public final String target;
    public final boolean confirm;

    public AlertButton(String label, String text, AlertMessage.Level level, String target, boolean confirm) {
        this.label = label;
        this.text = text;
        this.level = level;
        this.target = target == null ? TARGET_CURRENT : target.trim();
        this.confirm = confirm;
    }

    public static List<AlertButton> load(Context c) {
        List<AlertButton> out = new ArrayList<>();
        Parcelable[] entries = ManagedConfig.restrictions(c).getParcelableArray(KEY_BUTTONS);
        if (entries != null) {
            for (Parcelable p : entries) {
                if (!(p instanceof Bundle)) continue;
                Bundle b = (Bundle) p;
                String text = trim(b.getString("text"));
                String label = trim(b.getString("label"));
                if (TextUtils.isEmpty(text)) text = label;
                if (TextUtils.isEmpty(text)) continue;
                if (TextUtils.isEmpty(label)) label = text;
                AlertMessage.Level level = AlertMessage.Level.parse(b.getString("level"), AlertMessage.Level.NOTICE);
                boolean confirm = b.containsKey("confirm") ? b.getBoolean("confirm")
                        : level == AlertMessage.Level.ALARM;
                out.add(new AlertButton(label, text, level, b.getString("target"), confirm));
            }
            return out; // an MDM-provided (even empty) list replaces the defaults
        }
        out.add(new AlertButton(c.getString(R.string.alertDefEmergency), c.getString(R.string.alertDefEmergencyText),
                AlertMessage.Level.ALARM, TARGET_CURRENT, true));
        out.add(new AlertButton(c.getString(R.string.alertDefBackup), c.getString(R.string.alertDefBackupText),
                AlertMessage.Level.ALARM, TARGET_CURRENT, true));
        out.add(new AlertButton(c.getString(R.string.alertDefReturn), c.getString(R.string.alertDefReturnText),
                AlertMessage.Level.NOTICE, TARGET_CURRENT, false));
        out.add(new AlertButton(c.getString(R.string.alertDefClear), c.getString(R.string.alertDefClearText),
                AlertMessage.Level.NOTICE, TARGET_CURRENT, false));
        return out;
    }

    private static String trim(String s) {
        return s == null ? null : s.trim();
    }
}
