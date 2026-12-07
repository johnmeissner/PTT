/*
 * Radiomesh PTT
 *
 * This program is free software: you can redistribute it and/or modify
 * it under the terms of the GNU General Public License as published by
 * the Free Software Foundation, either version 3 of the License, or
 * (at your option) any later version.
 *
 * This program is distributed in the hope that it will be useful,
 * but WITHOUT ANY WARRANTY; without even the implied warranty of
 * MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
 * GNU General Public License for more details.
 *
 * You should have received a copy of the GNU General Public License
 * along with this program.  If not, see <http://www.gnu.org/licenses/>.
 */

package me.radiomesh.ptt.service;

import android.app.Notification;
import android.app.PendingIntent;
import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;
import android.content.IntentFilter;
import android.content.SharedPreferences;
import android.content.pm.ServiceInfo;
import android.media.AudioManager;
import android.media.MediaRecorder;
import android.os.Binder;
import android.os.Build;
import android.os.Bundle;
import android.os.Handler;
import android.os.IBinder;
import android.os.PowerManager;
import android.os.Looper;
import android.text.TextUtils;
import android.util.Log;
import android.widget.Toast;

import androidx.core.app.NotificationCompat;
import androidx.core.content.ContextCompat;

import java.security.cert.X509Certificate;
import java.util.ArrayList;
import java.util.Collections;
import java.util.Comparator;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Locale;
import java.util.Set;
import java.util.concurrent.CopyOnWriteArraySet;

import me.radiomesh.ptt.BuildConfig;
import me.radiomesh.ptt.Prefs;
import me.radiomesh.ptt.PttApp;
import me.radiomesh.ptt.R;
import me.radiomesh.ptt.alerts.AlertButton;
import me.radiomesh.ptt.alerts.AlertEntry;
import me.radiomesh.ptt.alerts.AlertMessage;
import me.radiomesh.ptt.bluetooth.BluetoothPttController;
import me.radiomesh.ptt.managed.ManagedConfig;
import me.radiomesh.ptt.server.ServerEntry;
import me.radiomesh.ptt.server.ServerStore;
import me.radiomesh.ptt.ui.MainActivity;
import me.radiomesh.ptt.util.ClientCertificate;
import me.radiomesh.ptt.util.TrustStore;
import se.lublin.humla.Constants;
import se.lublin.humla.HumlaService;
import se.lublin.humla.model.IChannel;
import se.lublin.humla.model.IUser;
import se.lublin.humla.model.TalkState;
import se.lublin.humla.util.HumlaException;
import se.lublin.humla.util.HumlaObserver;

/**
 * The radio: a Mumble session (via Humla) that is always in push-to-talk mode, plus the state a
 * PTT screen needs — talkgroups (channels), who is talking now and who talked last.
 */
public class PttService extends HumlaService implements SharedPreferences.OnSharedPreferenceChangeListener {
    private static final String TAG = "PttService";
    public static final String ACTION_DISCONNECT = "me.radiomesh.ptt.action.DISCONNECT";
    public static final String ACTION_DISMISS_ALERT = "me.radiomesh.ptt.action.DISMISS_ALERT";
    private static final int NOTIFICATION_ID = 1;
    private static final int ALERT_NOTIFICATION_ID = 2;
    /** Alarms are limited to one per 5 s per phone, other messages to one per second. */
    private static final long ALARM_MIN_INTERVAL_MS = 5000;
    private static final long MESSAGE_MIN_INTERVAL_MS = 1000;
    private static final int HISTORY_MAX = 100;
    private static final int RECONNECT_DELAY_MS = 5000;

    /** UI callbacks, always on the main thread. */
    public interface Listener {
        /** Connection, talker or talkgroup state changed: re-read the getters. */
        void onRadioStateChanged();

        /** The server's certificate isn't trusted; ask the user. */
        void onUntrustedServer(X509Certificate certificate);

        /** A short message for the user (permission denied, errors). */
        void onRadioMessage(String message);
    }

    /** A channel shown as a talkgroup. */
    public static final class Talkgroup {
        public final int id;
        public final String name;
        public final String path;
        public final int depth;

        Talkgroup(int id, String name, String path, int depth) {
            this.id = id;
            this.name = name;
            this.path = path;
            this.depth = depth;
        }
    }

    public enum RadioState {OFFLINE, CONNECTING, ONLINE, RECONNECTING}

    /** A received alarm or notice, shown in the banner until dismissed. */
    public static final class Alert {
        public final String from;
        public final String talkgroup;
        public final long time;
        public final String text;
        public final AlertMessage.Level level;

        Alert(String from, String talkgroup, long time, String text, AlertMessage.Level level) {
            this.from = from;
            this.talkgroup = talkgroup;
            this.time = time;
            this.text = text;
            this.level = level;
        }
    }

    public class LocalBinder extends Binder {
        public PttService getService() {
            return PttService.this;
        }
    }

    private final Handler mMain = new Handler(Looper.getMainLooper());
    private final Set<Listener> mListeners = new CopyOnWriteArraySet<>();
    private final LinkedHashMap<Integer, String> mReceiving = new LinkedHashMap<>();
    private String mLastTalker;
    private String mLastTalkerTalkgroup;
    private long mLastTalkerTime;
    private boolean mSelfTalking;
    private boolean mUserDisconnect;
    private boolean mJoinedInitial;
    private ServerEntry mEntry;
    private X509Certificate mPendingUntrusted;
    private String mLastError;
    private Tones mTones;
    private Alarm mAlarm;
    private Alert mActiveAlert;
    private long mLastAlarmSent, mLastMessageSent;
    /** Newest first. */
    private final java.util.LinkedList<AlertEntry> mHistory = new java.util.LinkedList<>();
    private final java.util.LinkedHashSet<String> mSeenIds = new java.util.LinkedHashSet<>();
    private int mUnread;
    private BluetoothPttController mBluetooth;
    private BroadcastReceiver mRestrictionsReceiver;

    private final Runnable mTxTimeout = () -> {
        if (mSelfTalking) {
            Log.i(TAG, "Transmit timeout");
            setTalkingState(false);
            if (mTones != null) mTones.denied();
            notifyMessage(getString(R.string.txTimeout));
        }
    };

    // ------------------------------------------------------------------ connect

    /** Builds the Humla connect intent for a server and starts the service with it. */
    public static void connect(Context context, ServerEntry entry) {
        connect(context, entry, false);
    }

    /** @param force reconnect even if already connected to this server (e.g. its settings changed) */
    public static void connect(Context context, ServerEntry entry, boolean force) {
        Context app = context.getApplicationContext();
        new Thread(() -> {
            byte[] cert = ClientCertificate.get(app); // generated once, may take a moment
            Intent i = buildConnectIntent(app, entry, cert);
            i.putExtra(EXTRA_FORCE, force);
            new Handler(Looper.getMainLooper()).post(() -> {
                try {
                    app.startService(i);
                } catch (RuntimeException e) {
                    Log.e(TAG, "Could not start service", e);
                    Toast.makeText(app, R.string.cannotStartInBackground, Toast.LENGTH_LONG).show();
                }
            });
        }, "PttConnect").start();
    }

    /** Voice-call audio requested by the last connect intent (the session starts with it). */
    private static volatile boolean sConnectCallAudio;
    private boolean mCallAudio;

    /** True while radio audio plays as a voice call (through a Bluetooth headset). */
    public boolean isVoiceCallAudio() {
        return mCallAudio;
    }

    private static Intent buildConnectIntent(Context c, ServerEntry entry, byte[] cert) {
        // Voice-call audio only with a Bluetooth headset connected; otherwise Android would play
        // it through the earpiece. The Bluetooth controller switches when one comes or goes.
        boolean bt = Prefs.bool(c, Prefs.BT_AUTO_SCO, false) && BluetoothPttController.headsetAvailable(c);
        sConnectCallAudio = bt;
        Intent i = new Intent(c, PttService.class);
        i.setAction(HumlaService.ACTION_CONNECT);
        i.putExtra(EXTRAS_SERVER, entry.toHumla(Prefs.username(c)));
        i.putExtra(EXTRA_SERVER_ID, entry.id);
        i.putExtra(EXTRAS_CLIENT_NAME, c.getString(R.string.app_name) + " " + BuildConfig.VERSION_NAME);
        i.putExtra(EXTRAS_TRANSMIT_MODE, Constants.TRANSMIT_PUSH_TO_TALK);
        i.putExtra(EXTRAS_AUTO_RECONNECT, Prefs.bool(c, Prefs.AUTO_RECONNECT, true));
        i.putExtra(EXTRAS_AUTO_RECONNECT_DELAY, RECONNECT_DELAY_MS);
        i.putExtra(EXTRAS_USE_OPUS, true);
        i.putExtra(EXTRAS_FORCE_TCP, Prefs.bool(c, Prefs.FORCE_TCP, false));
        i.putExtra(EXTRAS_USE_TOR, false);
        i.putExtra(EXTRAS_INPUT_RATE, 48000);
        i.putExtra(EXTRAS_INPUT_QUALITY, Prefs.integer(c, Prefs.INPUT_BITRATE, 40000));
        i.putExtra(EXTRAS_FRAMES_PER_PACKET, Integer.parseInt(Prefs.string(c, Prefs.FRAMES_PER_PACKET, "2")));
        i.putExtra(EXTRAS_AMPLITUDE_BOOST, Prefs.integer(c, Prefs.INPUT_VOLUME, 100) / 100f);
        i.putExtra(EXTRAS_DETECTION_THRESHOLD, 0.5f);
        i.putExtra(EXTRAS_HALF_DUPLEX, Prefs.bool(c, Prefs.HALF_DUPLEX, false));
        i.putExtra(EXTRAS_ENABLE_PREPROCESSOR, Prefs.bool(c, Prefs.PREPROCESSOR, true));
        i.putExtra(EXTRAS_ECHO_CANCELLATION_METHOD, "none");
        // Bluetooth headset/speaker-mic audio only follows the "communication" route.
        i.putExtra(EXTRAS_AUDIO_SOURCE, bt ? MediaRecorder.AudioSource.VOICE_COMMUNICATION
                : MediaRecorder.AudioSource.MIC);
        i.putExtra(EXTRAS_AUDIO_STREAM, bt ? AudioManager.STREAM_VOICE_CALL : AudioManager.STREAM_MUSIC);
        i.putStringArrayListExtra(EXTRAS_ACCESS_TOKENS, new ArrayList<>());
        i.putExtra(EXTRAS_TRUST_STORE, TrustStore.path(c));
        i.putExtra(EXTRAS_TRUST_STORE_PASSWORD, TrustStore.PASSWORD);
        i.putExtra(EXTRAS_TRUST_STORE_FORMAT, TrustStore.FORMAT);
        if (cert != null) i.putExtra(EXTRAS_CERTIFICATE, cert);
        return i;
    }

    private static final String EXTRA_SERVER_ID = "ptt_server_id";
    private static final String EXTRA_FORCE = "ptt_force";
    private static final long SWITCH_TIMEOUT_MS = 5000;
    /** Connect request waiting for the previous session to finish disconnecting. */
    private Intent mPendingConnect;
    private final Runnable mPendingTimeout = () -> {
        Log.w(TAG, "Old session didn't report disconnect in time; connecting anyway");
        runPendingConnect();
    };

    @Override
    public int onStartCommand(Intent intent, int flags, int startId) {
        if (intent != null && ACTION_DISCONNECT.equals(intent.getAction())) {
            userDisconnect();
            return START_NOT_STICKY;
        }
        if (intent != null && ACTION_DISMISS_ALERT.equals(intent.getAction())) {
            dismissAlert();
            return START_NOT_STICKY;
        }
        if (intent != null && ACTION_CONNECT.equals(intent.getAction())) {
            long id = intent.getLongExtra(EXTRA_SERVER_ID, Long.MIN_VALUE);
            boolean force = intent.getBooleanExtra(EXTRA_FORCE, false);
            boolean busy = isConnectionEstablished() || getConnectionState() == ConnectionState.CONNECTING;
            if (busy) {
                if (!force && mEntry != null && mEntry.id == id) {
                    return START_NOT_STICKY; // already on this server
                }
                // Humla applies a connect request's settings (and rebuilds audio) immediately, which
                // fails while the old session is still shutting down. So disconnect first and
                // connect once the old session is gone (see onDisconnected).
                Log.i(TAG, "Switching server: waiting for the current session to close");
                mPendingConnect = intent;
                mMain.removeCallbacks(mPendingTimeout);
                mMain.postDelayed(mPendingTimeout, SWITCH_TIMEOUT_MS);
                cancelReconnect();
                disconnect();
                return START_NOT_STICKY;
            }
            cancelReconnect();
            prepareSession(id);
        }
        return startHumla(intent, flags, startId);
    }

    private void prepareSession(long id) {
        mEntry = ServerStore.find(this, id);
        mUserDisconnect = false;
        mJoinedInitial = false;
        mPendingUntrusted = null;
        mLastError = null;
        mReceiving.clear();
        mMissingReported = null;
        Prefs.get(this).edit().putLong(Prefs.LAST_SERVER_ID, id).apply();
        rememberAppliedAudioPrefs();
    }

    private void runPendingConnect() {
        mMain.removeCallbacks(mPendingTimeout);
        Intent i = mPendingConnect;
        mPendingConnect = null;
        if (i == null) return;
        prepareSession(i.getLongExtra(EXTRA_SERVER_ID, Long.MIN_VALUE));
        startHumla(i, 0, 0);
    }

    /** Hands a request to Humla; a failure there must never take the app down. */
    private int startHumla(Intent intent, int flags, int startId) {
        try {
            return super.onStartCommand(intent, flags, startId);
        } catch (RuntimeException e) {
            Log.e(TAG, "Connect failed", e);
            mLastError = e.getMessage();
            notifyChanged();
            return START_NOT_STICKY;
        }
    }

    /** Retry now (e.g. after trusting a certificate). */
    public void reconnectNow() {
        mUserDisconnect = false;
        mPendingUntrusted = null;
        try {
            connect();
        } catch (RuntimeException e) {
            Log.e(TAG, "Reconnect failed", e);
        }
    }

    public void userDisconnect() {
        mUserDisconnect = true;
        mPendingConnect = null;
        mMain.removeCallbacks(mPendingTimeout);
        mMain.removeCallbacks(mTxTimeout);
        cancelReconnect();
        if (isConnectionEstablished() || getConnectionState() == ConnectionState.CONNECTING) {
            disconnect();
        } else {
            stopForegroundCompat();
            notifyChanged();
        }
    }

    // ------------------------------------------------------------------ lifecycle

    @Override
    public void onCreate() {
        super.onCreate();
        sRunning = this;
        registerObserver(mObserver);
        Prefs.get(this).registerOnSharedPreferenceChangeListener(this);
        mTones = new Tones(this);
        mAlarm = new Alarm(this);
        mBluetooth = new BluetoothPttController(this, mBluetoothHost);
        mRestrictionsReceiver = new BroadcastReceiver() {
            @Override
            public void onReceive(Context context, Intent intent) {
                onRestrictionsChanged();
            }
        };
        ContextCompat.registerReceiver(this, mRestrictionsReceiver,
                new IntentFilter(Intent.ACTION_APPLICATION_RESTRICTIONS_CHANGED),
                ContextCompat.RECEIVER_EXPORTED); // protected system broadcast
        IntentFilter screen = new IntentFilter(Intent.ACTION_SCREEN_OFF);
        screen.addAction(Intent.ACTION_SCREEN_ON);
        ContextCompat.registerReceiver(this, mScreenReceiver, screen,
                ContextCompat.RECEIVER_EXPORTED); // protected system broadcasts
    }

    // ------------------------------------------------------------------ battery

    private final BroadcastReceiver mScreenReceiver = new BroadcastReceiver() {
        @Override
        public void onReceive(Context context, Intent intent) {
            applyKeepalive();
        }
    };

    /**
     * Screen off: ping over TCP only, every {@link Prefs#KEEPALIVE_SCREEN_OFF} seconds, instead of
     * TCP+UDP every 5 s, so the phone's radio can drop to its low-power state between pings.
     * Voice keeps flowing (over TCP); the connection's wake lock is unchanged.
     */
    private void applyKeepalive() {
        se.lublin.humla.net.HumlaConnection c = getConnection();
        if (c == null || !c.isSynchronized()) return;
        int seconds = Prefs.integer(this, Prefs.KEEPALIVE_SCREEN_OFF, Prefs.KEEPALIVE_SCREEN_OFF_DEFAULT);
        PowerManager pm = (PowerManager) getSystemService(POWER_SERVICE);
        boolean screenOff = pm != null && !pm.isInteractive();
        c.setLowPowerKeepalive(seconds > 0 && screenOff, seconds > 0 ? seconds : Prefs.KEEPALIVE_SCREEN_OFF_DEFAULT);
    }

    @Override
    public void onDestroy() {
        if (sRunning == this) sRunning = null;
        mMain.removeCallbacks(mEmergencyFire);
        try {
            unregisterReceiver(mRestrictionsReceiver);
        } catch (IllegalArgumentException ignored) {
        }
        try {
            unregisterReceiver(mScreenReceiver);
        } catch (IllegalArgumentException ignored) {
        }
        Prefs.get(this).unregisterOnSharedPreferenceChangeListener(this);
        unregisterObserver(mObserver);
        mBluetooth.release();
        mTones.release();
        mAlarm.stop();
        super.onDestroy();
    }

    @Override
    public IBinder onBind(Intent intent) {
        return new LocalBinder();
    }

    public void addListener(Listener l) {
        mListeners.add(l);
    }

    public void removeListener(Listener l) {
        mListeners.remove(l);
    }

    private void notifyChanged() {
        mMain.post(() -> {
            updateNotification();
            for (Listener l : mListeners) l.onRadioStateChanged();
        });
    }

    private void notifyMessage(String msg) {
        mMain.post(() -> {
            if (mListeners.isEmpty()) {
                Toast.makeText(this, msg, Toast.LENGTH_SHORT).show();
            }
            for (Listener l : mListeners) l.onRadioMessage(msg);
        });
    }

    // ------------------------------------------------------------------ state for the UI

    public RadioState getRadioState() {
        if (isSynchronized()) return RadioState.ONLINE;
        if (isReconnecting()) return RadioState.RECONNECTING;
        ConnectionState s = getConnectionState();
        if (s == ConnectionState.CONNECTING || s == ConnectionState.CONNECTED) return RadioState.CONNECTING;
        return RadioState.OFFLINE;
    }

    public ServerEntry getServerEntry() {
        return mEntry;
    }

    public String getLastError() {
        return mLastError;
    }

    public X509Certificate getPendingUntrusted() {
        return mPendingUntrusted;
    }

    public boolean isSelfTalking() {
        return mSelfTalking;
    }

    /** Name of who is talking now (most recent if several), or null. */
    public String getCurrentTalker() {
        String last = null;
        for (String n : mReceiving.values()) last = n;
        return last;
    }

    public int getReceivingCount() {
        return mReceiving.size();
    }

    public String getLastTalker() {
        return mLastTalker;
    }

    public String getLastTalkerTalkgroup() {
        return mLastTalkerTalkgroup;
    }

    public long getLastTalkerTime() {
        return mLastTalkerTime;
    }

    public Talkgroup getCurrentTalkgroup() {
        IChannel c = sessionChannel();
        return c == null ? null : new Talkgroup(c.getId(), displayName(c), pathOf(c), 0);
    }

    /** Talkgroups to show: the server's configured list, or every channel. */
    public List<Talkgroup> getTalkgroups() {
        return getTalkgroups(true);
    }

    /** @param includeCurrent also list the channel we're in when it isn't one of the talkgroups */
    private List<Talkgroup> getTalkgroups(boolean includeCurrent) {
        List<Talkgroup> out = new ArrayList<>();
        if (!isSynchronized()) return out;
        IChannel root;
        try {
            root = getRootChannel();
        } catch (RuntimeException e) {
            return out;
        }
        if (root == null) return out;
        IChannel current = sessionChannel();
        List<? extends IChannel> subs = root.getSubchannels();
        boolean filtered = false;
        if (mEntry != null && !mEntry.talkgroups.isEmpty()) {
            List<String> missing = new ArrayList<>();
            for (String p : mEntry.talkgroups) {
                IChannel c = findChannel(root, p);
                if (c == null) missing.add(p);
                else if (!contains(out, c.getId())) out.add(new Talkgroup(c.getId(), displayName(c), pathOf(c), 0));
            }
            filtered = !out.isEmpty();
            reportMissingTalkgroups(missing, out.isEmpty());
        }
        if (!filtered) {
            // No list configured, or none of its names exist here: show every channel. The root
            // channel is usually just a lobby, so it's listed only if it's all there is.
            if (subs == null || subs.isEmpty()) {
                out.add(new Talkgroup(root.getId(), displayName(root), "", 0));
            } else {
                flatten(root, 0, out);
            }
        }
        // Always show where we are (e.g. the root lobby, or a channel outside the configured list).
        if (includeCurrent && current != null && !contains(out, current.getId())) {
            out.add(0, new Talkgroup(current.getId(), displayName(current), pathOf(current), 0));
        }
        return out;
    }

    private String mMissingReported;

    /** Tells the user (once per connection and list) which configured talkgroups don't exist. */
    private void reportMissingTalkgroups(List<String> missing, boolean noneMatched) {
        if (missing.isEmpty()) return;
        String key = missing.toString();
        if (key.equals(mMissingReported)) return;
        mMissingReported = key;
        String names = TextUtils.join(", ", missing);
        Log.w(TAG, "Configured talkgroups not on this server: " + names);
        notifyMessage(getString(noneMatched ? R.string.talkgroupsNoneMatch : R.string.talkgroupsSomeMissing, names));
    }

    private void flatten(IChannel parent, int depth, List<Talkgroup> out) {
        List<IChannel> subs = new ArrayList<>();
        for (IChannel c : parent.getSubchannels()) if (c != null) subs.add(c);
        Collections.sort(subs, Comparator.<IChannel>comparingInt(IChannel::getPosition)
                .thenComparing(c -> c.getName() == null ? "" : c.getName().toLowerCase(Locale.ROOT)));
        for (IChannel c : subs) {
            out.add(new Talkgroup(c.getId(), displayName(c), pathOf(c), depth));
            flatten(c, depth + 1, out);
        }
    }

    private static String displayName(IChannel c) {
        return TextUtils.isEmpty(c.getName()) ? "#" + c.getId() : c.getName();
    }

    private static String pathOf(IChannel c) {
        StringBuilder sb = new StringBuilder();
        IChannel cur = c;
        while (cur != null && cur.getParent() != null) {
            sb.insert(0, sb.length() == 0 ? cur.getName() : cur.getName() + "/");
            cur = cur.getParent();
        }
        return sb.toString();
    }

    /** Case-insensitive path lookup from root; a bare name is also searched anywhere. */
    static IChannel findChannel(IChannel root, String path) {
        if (root == null || path == null) return null;
        List<String> segs = new ArrayList<>();
        for (String p : path.split("/")) if (!norm(p).isEmpty()) segs.add(p);
        if (segs.isEmpty()) return root;
        if (segs.size() > 1 && same(segs.get(0), root.getName())) segs.remove(0);
        IChannel c = root;
        for (String seg : segs) {
            IChannel next = null;
            for (IChannel sub : c.getSubchannels()) {
                if (sub != null && same(seg, sub.getName())) {
                    next = sub;
                    break;
                }
            }
            c = next;
            if (c == null) break;
        }
        if (c == null && segs.size() == 1) c = searchTree(root, segs.get(0));
        return c;
    }

    /** Channel names compare ignoring case, extra/odd whitespace and surrounding quotes. */
    static String norm(String s) {
        if (s == null) return "";
        String t = s.replace('\u00A0', ' ').replace('\u2007', ' ').replace('\u202F', ' ')
                .replace("\u200B", "").replace("\uFEFF", "");
        t = t.trim();
        if (t.length() >= 2 && (t.startsWith("\"") && t.endsWith("\"") || t.startsWith("'") && t.endsWith("'"))) {
            t = t.substring(1, t.length() - 1).trim();
        }
        return t.replaceAll("\\s+", " ").toLowerCase(Locale.ROOT);
    }

    private static boolean same(String a, String b) {
        return norm(a).equals(norm(b));
    }

    private static IChannel searchTree(IChannel root, String name) {
        for (IChannel sub : root.getSubchannels()) {
            if (sub == null) continue;
            if (same(name, sub.getName())) return sub;
            IChannel f = searchTree(sub, name);
            if (f != null) return f;
        }
        return null;
    }

    private IChannel sessionChannel() {
        if (!isSynchronized()) return null;
        try {
            return getSessionChannel();
        } catch (RuntimeException e) {
            return null;
        }
    }

    private int selfSession() {
        try {
            return isSynchronized() ? getSessionId() : -1;
        } catch (RuntimeException e) {
            return -1;
        }
    }

    // ------------------------------------------------------------------ actions

    public void selectTalkgroup(Talkgroup tg) {
        if (!isSynchronized()) return;
        try {
            joinChannel(tg.id);
            if (mEntry != null) Prefs.setLastTalkgroup(this, mEntry.id, tg.path);
        } catch (RuntimeException e) {
            Log.w(TAG, "join failed", e);
        }
    }

    // ------------------------------------------------------------------ alerts

    public enum AlertResult {SENT, OFFLINE, TOO_SOON, NO_TARGET, EMPTY, FAILED}

    /** The hold-to-alert button: an emergency alarm to the current talkgroup. */
    public AlertResult sendAlert() {
        return sendAlert(getString(R.string.alertDefEmergencyText), AlertMessage.Level.ALARM,
                AlertButton.TARGET_CURRENT);
    }

    /**
     * Sends a message as a Mumble channel text message.
     *
     * @param target {@link AlertButton#TARGET_CURRENT} (the talkgroup you're on),
     *               {@link AlertButton#TARGET_ALL} (every channel on this server) or a channel name/path
     */
    public AlertResult sendAlert(String text, AlertMessage.Level level, String target) {
        if (text == null || text.trim().isEmpty()) return AlertResult.EMPTY;
        IChannel current = sessionChannel();
        if (current == null) return AlertResult.OFFLINE;
        IChannel ch = current;
        boolean tree = false;
        if (AlertButton.TARGET_ALL.equalsIgnoreCase(target)) {
            try {
                ch = getRootChannel();
            } catch (RuntimeException e) {
                return AlertResult.OFFLINE;
            }
            tree = true;
        } else if (target != null && !target.trim().isEmpty()) {
            try {
                ch = findChannel(getRootChannel(), target);
            } catch (RuntimeException e) {
                ch = null;
            }
            if (ch == null) return AlertResult.NO_TARGET;
        }
        long now = System.currentTimeMillis();
        if (now - mLastMessageSent < MESSAGE_MIN_INTERVAL_MS
                || (level == AlertMessage.Level.ALARM && now - mLastAlarmSent < ALARM_MIN_INTERVAL_MS)) {
            return AlertResult.TOO_SOON;
        }
        String id = AlertMessage.newId();
        String from = Prefs.username(this);
        try {
            sendChannelTextMessage(ch.getId(), AlertMessage.format(level, text, from, id), tree);
        } catch (RuntimeException e) {
            Log.w(TAG, "Alert failed", e);
            return AlertResult.FAILED;
        }
        mLastMessageSent = now;
        if (level == AlertMessage.Level.ALARM) mLastAlarmSent = now;
        rememberId(id);
        String where = tree ? getString(R.string.alertTargetAll) : displayName(ch);
        addHistory(new AlertEntry(level, text.trim(), from, where, now, true));
        if (level != AlertMessage.Level.TEXT) mAlarm.sentConfirmation();
        Log.i(TAG, "Sent " + level + " to " + where);
        notifyChanged();
        return AlertResult.SENT;
    }

    public Alert getActiveAlert() {
        return mActiveAlert;
    }

    public void dismissAlert() {
        mAlarm.stop();
        mActiveAlert = null;
        androidx.core.app.NotificationManagerCompat.from(this).cancel(ALERT_NOTIFICATION_ID);
        notifyChanged();
    }

    /** Recent messages, newest first. */
    public List<AlertEntry> getHistory() {
        return new ArrayList<>(mHistory);
    }

    public int getUnreadCount() {
        return mUnread;
    }

    public void markRead() {
        if (mUnread == 0) return;
        mUnread = 0;
        notifyChanged();
    }

    private void addHistory(AlertEntry e) {
        mHistory.addFirst(e);
        while (mHistory.size() > HISTORY_MAX) mHistory.removeLast();
    }

    /** @return false if this id was already seen (e.g. the same alert relayed twice) */
    private boolean rememberId(String id) {
        if (id == null) return true;
        if (!mSeenIds.add(id)) return false;
        while (mSeenIds.size() > 500) {
            java.util.Iterator<String> it = mSeenIds.iterator();
            it.next();
            it.remove();
        }
        return true;
    }

    private void onMessageReceived(String html, String actorName, boolean fromServer) {
        AlertMessage m = AlertMessage.parse(html, actorName);
        if (!rememberId(m.id)) return;
        if (m.text.isEmpty() && m.level == AlertMessage.Level.TEXT) return;
        Talkgroup tg = getCurrentTalkgroup();
        String where = tg != null ? tg.name : null;
        long now = System.currentTimeMillis();
        String from = TextUtils.isEmpty(m.from) ? "?" : m.from;
        addHistory(new AlertEntry(m.level, m.text, from, where, now, false));
        // Server notices (e.g. its warning about features this client lacks) don't count as unread.
        if (!fromServer || m.level != AlertMessage.Level.TEXT) mUnread++;
        if (m.level == AlertMessage.Level.TEXT) {
            notifyChanged();
            return;
        }
        // An alarm always takes the banner; a notice doesn't replace an alarm still showing.
        if (m.level == AlertMessage.Level.ALARM || mActiveAlert == null
                || mActiveAlert.level != AlertMessage.Level.ALARM) {
            mActiveAlert = new Alert(from, where, now, m.text, m.level);
        }
        Log.i(TAG, m.level + " from " + from);
        boolean sound = Prefs.bool(this, Prefs.ALERT_SOUND, true);
        boolean vibrate = Prefs.bool(this, Prefs.ALERT_VIBRATE, true);
        if (m.level == AlertMessage.Level.ALARM) {
            if (sound || vibrate) {
                mAlarm.start(Math.max(1, Prefs.integer(this, Prefs.ALERT_DURATION, 10)), sound, vibrate);
            }
        } else if (!mAlarm.isRunning()) {
            mAlarm.chime(sound, vibrate);
        }
        showAlertNotification(mActiveAlert);
        notifyChanged();
    }

    private void showAlertNotification(Alert a) {
        int piFlags = PendingIntent.FLAG_UPDATE_CURRENT | PendingIntent.FLAG_IMMUTABLE;
        PendingIntent open = PendingIntent.getActivity(this, 2,
                new Intent(this, MainActivity.class).addFlags(Intent.FLAG_ACTIVITY_SINGLE_TOP), piFlags);
        PendingIntent dismiss = PendingIntent.getService(this, 3,
                new Intent(this, PttService.class).setAction(ACTION_DISMISS_ALERT), piFlags);
        boolean alarm = a.level == AlertMessage.Level.ALARM;
        String who = a.talkgroup != null ? getString(R.string.alertNotifText, a.from, a.talkgroup) : a.from;
        String title = getString(alarm ? R.string.alertNotifTitle : R.string.noticeNotifTitle) + " · " + who;
        String body = TextUtils.isEmpty(a.text) ? who : a.text;
        Notification n = new NotificationCompat.Builder(this, PttApp.CHANNEL_ALERTS)
                .setSmallIcon(R.drawable.ic_alert)
                .setColor(ContextCompat.getColor(this, alarm ? R.color.tx : R.color.accent))
                .setContentTitle(title)
                .setContentText(body)
                .setStyle(new NotificationCompat.BigTextStyle().bigText(body))
                .setWhen(a.time)
                .setShowWhen(true)
                .setCategory(alarm ? NotificationCompat.CATEGORY_ALARM : NotificationCompat.CATEGORY_MESSAGE)
                .setPriority(alarm ? NotificationCompat.PRIORITY_MAX : NotificationCompat.PRIORITY_HIGH)
                .setVisibility(NotificationCompat.VISIBILITY_PUBLIC)
                .setContentIntent(open)
                .setDeleteIntent(dismiss)
                .setAutoCancel(true)
                .addAction(R.drawable.ic_alert, getString(R.string.alertDismiss), dismiss)
                .build();
        try {
            androidx.core.app.NotificationManagerCompat.from(this).notify(ALERT_NOTIFICATION_ID, n);
        } catch (SecurityException ignored) {
            // notifications not allowed; the in-app banner and alarm still work
        }
    }

    private static volatile PttService sRunning;

    /** The running service, for broadcast receivers (hardware PTT keys); null when not running. */
    public static PttService running() {
        return sRunning;
    }

    private boolean mHardKeyDown;
    private long mHardKeyAt;

    /**
     * A hardware PTT key (talk key in the app, or Samsung's XCover-key broadcast). The same press
     * can arrive both ways when the app is on screen; repeats within 400 ms count once, so toggle
     * mode doesn't switch straight back.
     */
    public void hardKey(boolean down) {
        long now = android.os.SystemClock.uptimeMillis();
        if (down == mHardKeyDown && now - mHardKeyAt < 400) return;
        mHardKeyDown = down;
        mHardKeyAt = now;
        if (down) pttDown();
        else pttUp();
    }

    // ------------------------------------------------------------------ emergency key

    private boolean mEmergencyDown;
    private long mEmergencyAt;
    private final Runnable mEmergencyFire = this::fireEmergencyKey;

    /** True if {@code keyCode} is the emergency key (long press = emergency alarm) and it's on. */
    public static boolean isEmergencyKey(Context c, int keyCode) {
        int key = Prefs.integer(c, Prefs.EMERGENCY_KEY, Prefs.EMERGENCY_KEY_DEFAULT);
        return key > 0 && keyCode == key && keyCode != Prefs.integer(c, Prefs.TALK_KEY, -1)
                && Prefs.integer(c, Prefs.EMERGENCY_HOLD, Prefs.EMERGENCY_HOLD_DEFAULT) > 0;
    }

    /**
     * Emergency key pressed/released (Samsung Top key by default). Held for
     * {@link Prefs#EMERGENCY_HOLD} seconds it sends an emergency alarm; a shorter press does
     * nothing. Repeats within 400 ms (key event + broadcast for the same press) count once.
     */
    public void emergencyKey(boolean down) {
        long now = android.os.SystemClock.uptimeMillis();
        if (down == mEmergencyDown && now - mEmergencyAt < 400) return;
        mEmergencyDown = down;
        mEmergencyAt = now;
        mMain.removeCallbacks(mEmergencyFire);
        if (!down) return;
        int hold = Prefs.integer(this, Prefs.EMERGENCY_HOLD, Prefs.EMERGENCY_HOLD_DEFAULT);
        if (hold <= 0) return;
        Log.i(TAG, "Emergency key held, alert in " + hold + " s");
        mMain.postDelayed(mEmergencyFire, hold * 1000L);
    }

    private void fireEmergencyKey() {
        String text = Prefs.string(this, Prefs.EMERGENCY_TEXT, "");
        if (text == null || text.trim().isEmpty()) text = getString(R.string.alertDefEmergencyText);
        String target = "all".equals(Prefs.string(this, Prefs.EMERGENCY_TARGET, "current"))
                ? AlertButton.TARGET_ALL : AlertButton.TARGET_CURRENT;
        AlertResult r = sendAlert(text.trim(), AlertMessage.Level.ALARM, target);
        Log.i(TAG, "Emergency key: " + r);
        if (r == AlertResult.SENT) {
            mMain.post(() -> android.widget.Toast.makeText(this, R.string.emergencyKeySent,
                    android.widget.Toast.LENGTH_SHORT).show());
        } else {
            mTones.denied();
        }
    }

    /** PTT pressed (screen button, hardware key, Bluetooth mic). */
    public void pttDown() {
        if (!isSynchronized()) {
            mTones.denied();
            return;
        }
        if (Prefs.bool(this, Prefs.PTT_TOGGLE, false)) {
            setTalkingState(!isTalking());
        } else if (!isTalking()) {
            setTalkingState(true);
        }
    }

    /** PTT released. In toggle mode releases are ignored (each press toggles). */
    public void pttUp() {
        if (!isSynchronized()) return;
        if (!Prefs.bool(this, Prefs.PTT_TOGGLE, false) && isTalking()) {
            setTalkingState(false);
        }
    }

    public void pttToggle() {
        if (isSynchronized()) setTalkingState(!isTalking());
    }

    // ------------------------------------------------------------------ Humla callbacks

    private final HumlaObserver mObserver = new HumlaObserver() {
        @Override
        public void onConnecting() {
            mMain.post(() -> {
                startForegroundCompat();
                notifyChanged();
            });
        }

        @Override
        public void onConnected() {
            mMain.post(() -> {
                mLastError = null;
                joinInitialTalkgroup();
                mCallAudio = sConnectCallAudio;
                Log.i(TAG, "Audio route: " + (mCallAudio ? "voice call (Bluetooth headset)" : "loudspeaker"));
                mTones.setStream(mCallAudio ? AudioManager.STREAM_VOICE_CALL : AudioManager.STREAM_MUSIC);
                mBluetooth.onConnected();
                applyKeepalive();
                notifyChanged();
            });
        }

        @Override
        public void onDisconnected(HumlaException e) {
            mMain.post(() -> {
                if (mPendingConnect != null) {
                    // Old session closed while switching servers: start the new one, stay foreground.
                    mBluetooth.onDisconnected();
                    mSelfTalking = false;
                    mMain.removeCallbacks(mTxTimeout);
                    runPendingConnect();
                    notifyChanged();
                    return;
                }
                mReceiving.clear();
                mSelfTalking = false;
                mMain.removeCallbacks(mTxTimeout);
                mBluetooth.onDisconnected();
                if (e != null && !mUserDisconnect) mLastError = e.getMessage();
                if (!isReconnecting()) {
                    stopForegroundCompat();
                    if (mUserDisconnect) stopSelf();
                }
                notifyChanged();
            });
        }

        @Override
        public void onTLSHandshakeFailed(X509Certificate[] chain) {
            if (chain == null || chain.length == 0) return;
            mMain.post(() -> {
                cancelReconnect();
                mPendingUntrusted = chain[0];
                for (Listener l : mListeners) l.onUntrustedServer(chain[0]);
                notifyChanged();
            });
        }

        @Override
        public void onChannelAdded(IChannel channel) {
            notifyChanged();
        }

        @Override
        public void onChannelStateUpdated(IChannel channel) {
            notifyChanged();
        }

        @Override
        public void onChannelRemoved(IChannel channel) {
            notifyChanged();
        }

        @Override
        public void onUserJoinedChannel(IUser user, IChannel newChannel, IChannel oldChannel) {
            mMain.post(() -> {
                if (user == null) return;
                if (user.getSession() == selfSession()) {
                    mReceiving.clear(); // new talkgroup, nobody is talking to us yet
                } else {
                    mReceiving.remove(user.getSession());
                }
                notifyChanged();
            });
        }

        @Override
        public void onUserRemoved(IUser user, String reason) {
            mMain.post(() -> {
                if (user != null && mReceiving.remove(user.getSession()) != null) notifyChanged();
            });
        }

        @Override
        public void onUserTalkStateUpdated(IUser user) {
            if (user == null) return;
            final int session = user.getSession();
            final String name = user.getName();
            final boolean talking = user.getTalkState() != TalkState.PASSIVE;
            mMain.post(() -> onTalkState(session, name, talking));
        }

        @Override
        public void onMessageLogged(se.lublin.humla.model.IMessage message) {
            if (message == null) return;
            final int actor = message.getActor();
            final String actorName = message.getActorName();
            final String body = message.getMessage();
            mMain.post(() -> {
                if (actor == selfSession()) return;
                onMessageReceived(body, actorName, actor <= 0);
            });
        }

        @Override
        public void onPermissionDenied(String reason) {
            notifyMessage(TextUtils.isEmpty(reason) ? getString(R.string.permissionDenied) : reason);
        }
    };

    private void onTalkState(int session, String name, boolean talking) {
        mBluetooth.onTalkState(session, talking);
        if (session == selfSession()) {
            if (talking == mSelfTalking) return;
            mSelfTalking = talking;
            mMain.removeCallbacks(mTxTimeout);
            if (talking) {
                if (Prefs.bool(this, Prefs.TX_TONES, true)) mTones.talkPermit();
                int timeout = Prefs.integer(this, Prefs.TX_TIMEOUT, 0);
                if (timeout > 0) mMain.postDelayed(mTxTimeout, timeout * 1000L);
            } else if (Prefs.bool(this, Prefs.TX_TONES, true)) {
                mTones.txEnd();
            }
            notifyChanged();
            return;
        }
        if (talking) {
            if (mReceiving.containsKey(session)) return;
            boolean wasIdle = mReceiving.isEmpty();
            mReceiving.put(session, name);
            Log.i(TAG, "RX start: " + name);
            if (wasIdle && Prefs.bool(this, Prefs.RX_TONES, true)) mTones.rxStart();
        } else {
            if (mReceiving.remove(session) == null) return;
            mLastTalker = name;
            mLastTalkerTime = System.currentTimeMillis();
            Talkgroup tg = getCurrentTalkgroup();
            mLastTalkerTalkgroup = tg == null ? null : tg.name;
            if (mReceiving.isEmpty() && Prefs.bool(this, Prefs.RX_TONES, true)) mTones.rxEnd();
        }
        notifyChanged();
    }

    /** After connecting: rejoin the last talkgroup, else the server's default, else the first. */
    private void joinInitialTalkgroup() {
        if (mJoinedInitial || mEntry == null) return;
        mJoinedInitial = true;
        IChannel root;
        try {
            root = getRootChannel();
        } catch (RuntimeException e) {
            return;
        }
        List<Talkgroup> allowed = getTalkgroups(false);
        IChannel target = null;
        String last = Prefs.lastTalkgroup(this, mEntry.id);
        if (last != null) target = findChannel(root, last);
        if (target != null && !mEntry.talkgroups.isEmpty() && !contains(allowed, target.getId())) {
            target = null;
        }
        if (target == null && !TextUtils.isEmpty(mEntry.defaultChannel)) {
            target = findChannel(root, mEntry.defaultChannel);
        }
        IChannel current = sessionChannel();
        if (target == null && !mEntry.talkgroups.isEmpty() && !allowed.isEmpty()
                && (current == null || !contains(allowed, current.getId()))) {
            target = getChannel(allowed.get(0).id);
        }
        if (target != null && (current == null || current.getId() != target.getId())) {
            try {
                joinChannel(target.getId());
            } catch (RuntimeException e) {
                Log.w(TAG, "initial join failed", e);
            }
        }
    }

    private static boolean contains(List<Talkgroup> list, int id) {
        for (Talkgroup t : list) if (t.id == id) return true;
        return false;
    }

    // ------------------------------------------------------------------ MDM changes

    private void onRestrictionsChanged() {
        ManagedConfig.syncSettings(this);
        if (mEntry == null || !mEntry.managed) {
            notifyChanged();
            return;
        }
        ServerEntry now = ServerStore.find(this, mEntry.id);
        if (now == null) {
            Log.i(TAG, "Managed server removed by policy; disconnecting");
            userDisconnect();
            return;
        }
        boolean reconnect = !TextUtils.equals(now.host, mEntry.host) || now.port != mEntry.port
                || !TextUtils.equals(now.password, mEntry.password)
                || !TextUtils.equals(now.username, mEntry.username);
        mEntry = now;
        if (reconnect) {
            Log.i(TAG, "Managed server changed by policy; reconnecting");
            connect(this, now, true);
        } else {
            notifyChanged();
        }
    }

    // ------------------------------------------------------------------ preferences

    private static final String[] AUDIO_KEYS = {Prefs.HALF_DUPLEX, Prefs.PREPROCESSOR,
            Prefs.INPUT_VOLUME, Prefs.INPUT_BITRATE, Prefs.FRAMES_PER_PACKET, Prefs.AUTO_RECONNECT};
    /** Values last handed to Humla, so re-saving the same value doesn't reload audio. */
    private final java.util.Map<String, Object> mApplied = new java.util.HashMap<>();

    private Object audioPrefValue(String key) {
        switch (key) {
            case Prefs.HALF_DUPLEX:
                return Prefs.bool(this, key, false);
            case Prefs.PREPROCESSOR:
            case Prefs.AUTO_RECONNECT:
                return Prefs.bool(this, key, true);
            case Prefs.INPUT_VOLUME:
                return Prefs.integer(this, key, 100);
            case Prefs.INPUT_BITRATE:
                return Prefs.integer(this, key, 40000);
            case Prefs.FRAMES_PER_PACKET:
                try {
                    return Integer.parseInt(Prefs.string(this, key, "2"));
                } catch (NumberFormatException e) {
                    return 2;
                }
            default:
                return null;
        }
    }

    /** Called when connecting: these are the values the connect intent carried. */
    private void rememberAppliedAudioPrefs() {
        mApplied.clear();
        for (String k : AUDIO_KEYS) mApplied.put(k, audioPrefValue(k));
    }

    @Override
    public void onSharedPreferenceChanged(SharedPreferences prefs, String key) {
        if (key == null) return;
        if (Prefs.KEEPALIVE_SCREEN_OFF.equals(key)) {
            applyKeepalive();
            return;
        }
        if (BluetoothPttController.isBluetoothPref(key) && !Prefs.BLE_ADDRESS.equals(key)) {
            mBluetooth.reconfigure();
            return;
        }
        Object value = audioPrefValue(key);
        if (value == null || value.equals(mApplied.get(key))) return;
        mApplied.put(key, value);
        Bundle extras = new Bundle();
        switch (key) {
            case Prefs.HALF_DUPLEX:
                extras.putInt(EXTRAS_TRANSMIT_MODE, Constants.TRANSMIT_PUSH_TO_TALK);
                extras.putBoolean(EXTRAS_HALF_DUPLEX, (Boolean) value);
                break;
            case Prefs.PREPROCESSOR:
                extras.putBoolean(EXTRAS_ENABLE_PREPROCESSOR, (Boolean) value);
                break;
            case Prefs.INPUT_VOLUME:
                extras.putFloat(EXTRAS_AMPLITUDE_BOOST, (Integer) value / 100f);
                break;
            case Prefs.INPUT_BITRATE:
                extras.putInt(EXTRAS_INPUT_QUALITY, (Integer) value);
                break;
            case Prefs.FRAMES_PER_PACKET:
                extras.putInt(EXTRAS_FRAMES_PER_PACKET, (Integer) value);
                break;
            case Prefs.AUTO_RECONNECT:
                extras.putBoolean(EXTRAS_AUTO_RECONNECT, (Boolean) value);
                break;
            default:
                return;
        }
        try {
            configureExtras(extras);
        } catch (Exception e) {
            Log.w(TAG, "Could not apply " + key, e);
        }
    }

    // ------------------------------------------------------------------ Bluetooth host

    private final BluetoothPttController.Host mBluetoothHost = new BluetoothPttController.Host() {
        @Override
        public boolean isSessionConnected() {
            return isSynchronized();
        }

        @Override
        public void pttDown() {
            PttService.this.pttDown();
        }

        @Override
        public void pttUp() {
            PttService.this.pttUp();
        }

        @Override
        public void pttToggle() {
            PttService.this.pttToggle();
        }

        @Override
        public boolean isBluetoothScoOn() {
            try {
                return usingBluetoothSco();
            } catch (RuntimeException e) {
                return false;
            }
        }

        @Override
        public void startBluetoothSco() {
            try {
                enableBluetoothSco();
            } catch (RuntimeException e) {
                Log.w(TAG, e);
            }
        }

        @Override
        public void stopBluetoothSco() {
            try {
                disableBluetoothSco();
            } catch (RuntimeException e) {
                Log.w(TAG, e);
            }
        }

        @Override
        public void setVoiceCallAudio(boolean on) {
            Bundle extras = new Bundle();
            extras.putInt(EXTRAS_AUDIO_SOURCE, on ? MediaRecorder.AudioSource.VOICE_COMMUNICATION
                    : MediaRecorder.AudioSource.MIC);
            extras.putInt(EXTRAS_AUDIO_STREAM, on ? AudioManager.STREAM_VOICE_CALL : AudioManager.STREAM_MUSIC);
            try {
                configureExtras(extras); // reloads audio
            } catch (Exception e) {
                Log.w(TAG, "Could not switch audio for Bluetooth headset", e);
            }
            mTones.setStream(on ? AudioManager.STREAM_VOICE_CALL : AudioManager.STREAM_MUSIC);
            mCallAudio = on;
        }

        @Override
        public boolean isVoiceCallAudio() {
            return mCallAudio;
        }
    };

    // ------------------------------------------------------------------ notification

    private Notification buildNotification() {
        String title = mEntry != null ? mEntry.displayName() : getString(R.string.app_name);
        String text;
        switch (getRadioState()) {
            case ONLINE: {
                Talkgroup tg = getCurrentTalkgroup();
                String talker = getCurrentTalker();
                if (mSelfTalking) text = getString(R.string.notifTransmitting);
                else if (talker != null) text = getString(R.string.notifReceiving, talker);
                else text = tg != null ? getString(R.string.notifOnTalkgroup, tg.name) : getString(R.string.stateOnline);
                break;
            }
            case RECONNECTING:
                text = getString(R.string.stateReconnecting);
                break;
            case CONNECTING:
                text = getString(R.string.stateConnecting);
                break;
            default:
                text = getString(R.string.stateOffline);
        }
        int piFlags = PendingIntent.FLAG_UPDATE_CURRENT | PendingIntent.FLAG_IMMUTABLE;
        PendingIntent open = PendingIntent.getActivity(this, 0,
                new Intent(this, MainActivity.class).addFlags(Intent.FLAG_ACTIVITY_SINGLE_TOP), piFlags);
        PendingIntent stop = PendingIntent.getService(this, 1,
                new Intent(this, PttService.class).setAction(ACTION_DISCONNECT), piFlags);
        return new NotificationCompat.Builder(this, PttApp.CHANNEL_CONNECTION)
                .setSmallIcon(R.drawable.ic_stat_ptt)
                .setContentTitle(title)
                .setContentText(text)
                .setContentIntent(open)
                .setOngoing(true)
                .setOnlyAlertOnce(true)
                .setShowWhen(false)
                .setCategory(NotificationCompat.CATEGORY_SERVICE)
                .setPriority(NotificationCompat.PRIORITY_LOW)
                .addAction(R.drawable.ic_power, getString(R.string.disconnect), stop)
                .build();
    }

    private boolean mForeground;

    private void startForegroundCompat() {
        if (mForeground) {
            updateNotification(); // already foreground (e.g. reconnecting in the background)
            return;
        }
        Notification n = buildNotification();
        try {
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
                startForeground(NOTIFICATION_ID, n, ServiceInfo.FOREGROUND_SERVICE_TYPE_MICROPHONE);
            } else {
                startForeground(NOTIFICATION_ID, n);
            }
            mForeground = true;
        } catch (RuntimeException e) {
            // e.g. Android 14+ refuses a microphone service while the app is in the background.
            Log.e(TAG, "startForeground failed", e);
        }
    }

    private void stopForegroundCompat() {
        if (!mForeground) return;
        mForeground = false;
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.N) {
            stopForeground(STOP_FOREGROUND_REMOVE);
        } else {
            stopForeground(true);
        }
    }

    private void updateNotification() {
        if (!mForeground) return;
        try {
            androidx.core.app.NotificationManagerCompat.from(this).notify(NOTIFICATION_ID, buildNotification());
        } catch (SecurityException ignored) {
            // POST_NOTIFICATIONS denied; the foreground notification still exists
        }
    }
}
