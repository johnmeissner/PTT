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

package me.radiomesh.ptt.ui;

import android.Manifest;
import android.content.BroadcastReceiver;
import android.content.ComponentName;
import android.content.Context;
import android.content.Intent;
import android.content.IntentFilter;
import android.content.ServiceConnection;
import android.content.pm.PackageManager;
import android.media.AudioManager;
import android.os.Build;
import android.os.Bundle;
import android.os.Handler;
import android.os.IBinder;
import android.os.Looper;
import android.text.InputType;
import android.text.TextUtils;
import android.text.format.DateUtils;
import android.view.KeyEvent;
import android.view.Menu;
import android.view.MenuItem;
import android.view.View;
import android.view.WindowManager;
import android.widget.EditText;
import android.widget.FrameLayout;
import android.widget.TextView;
import android.widget.Toast;

import androidx.annotation.NonNull;
import androidx.appcompat.app.AppCompatActivity;
import androidx.core.app.ActivityCompat;
import androidx.core.content.ContextCompat;
import androidx.recyclerview.widget.LinearLayoutManager;
import androidx.recyclerview.widget.RecyclerView;

import com.google.android.material.appbar.MaterialToolbar;
import com.google.android.material.dialog.MaterialAlertDialogBuilder;

import java.security.cert.X509Certificate;
import java.util.ArrayList;
import java.util.List;

import me.radiomesh.ptt.Prefs;
import me.radiomesh.ptt.R;
import me.radiomesh.ptt.bluetooth.BlePttClient;
import me.radiomesh.ptt.managed.ManagedConfig;
import me.radiomesh.ptt.server.ServerEntry;
import me.radiomesh.ptt.server.ServerStore;
import me.radiomesh.ptt.service.PttService;
import me.radiomesh.ptt.util.TrustStore;

/** The radio screen: talkgroups on top, talker display, and a big PTT button. */
public class MainActivity extends AppCompatActivity implements PttService.Listener {
    private static final int REQ_PERMISSIONS = 1;
    private static final String STATE_AUTO_DONE = "auto_connect_done";
    private static final String STATE_TAB = "tab";
    private static final int TAB_RADIO = 0, TAB_ALERTS = 1;

    private PttService mService;
    private boolean mAutoConnectDone;
    private boolean mPermissionsAsked;
    private boolean mCertDialogShown;
    private final Handler mHandler = new Handler(Looper.getMainLooper());

    private MaterialToolbar mToolbar;
    private RecyclerView mList;
    private TextView mEmpty;
    private TalkgroupAdapter mAdapter;
    private TextView mLcdTalkgroup, mLcdState, mLcdTalker, mLcdTalkerLabel, mLcdLast;
    private PttButtonView mPtt;
    private View mAlertBox, mAlertButton, mAlertBanner;
    private TextView mAlertTitle, mAlertText;
    private android.animation.ValueAnimator mAlertFlash;
    private com.google.android.material.tabs.TabLayout mTabs;
    private View mRadioPage, mAlertsPage;
    private AlertsPage mAlerts;
    private int mTicks;
    private long mShownAlertTime;

    private final Runnable mTicker = new Runnable() {
        @Override
        public void run() {
            renderLastTalker();
            if (++mTicks % 30 == 0 && mAlertsPage.getVisibility() == View.VISIBLE) mAlerts.tick();
            mHandler.postDelayed(this, 1000);
        }
    };

    private final ServiceConnection mConnection = new ServiceConnection() {
        @Override
        public void onServiceConnected(ComponentName name, IBinder binder) {
            mService = ((PttService.LocalBinder) binder).getService();
            mService.addListener(MainActivity.this);
            render();
            if (mService.getPendingUntrusted() != null) onUntrustedServer(mService.getPendingUntrusted());
            maybeAutoConnect();
        }

        @Override
        public void onServiceDisconnected(ComponentName name) {
            mService = null;
            render();
        }
    };

    private final BroadcastReceiver mRestrictionsReceiver = new BroadcastReceiver() {
        @Override
        public void onReceive(Context context, Intent intent) {
            ManagedConfig.syncSettings(context);
            invalidateOptionsMenu();
            applyWindowFlags();
            mAlerts.reloadConfig();
            setupTabs(currentTab());
            render();
            maybeAutoConnect();
        }
    };

    // ------------------------------------------------------------------ lifecycle

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        setContentView(R.layout.activity_main);
        Insets.apply(findViewById(R.id.root));
        mAutoConnectDone = savedInstanceState != null && savedInstanceState.getBoolean(STATE_AUTO_DONE);

        mToolbar = findViewById(R.id.toolbar);
        setSupportActionBar(mToolbar);
        mList = findViewById(R.id.talkgroups);
        mEmpty = findViewById(R.id.talkgroupsEmpty);
        mLcdTalkgroup = findViewById(R.id.lcdTalkgroup);
        mLcdState = findViewById(R.id.lcdState);
        mLcdTalker = findViewById(R.id.lcdTalker);
        mLcdTalkerLabel = findViewById(R.id.lcdTalkerLabel);
        mLcdLast = findViewById(R.id.lcdLast);
        mPtt = findViewById(R.id.ptt);
        mTabs = findViewById(R.id.tabs);
        mRadioPage = findViewById(R.id.radioPage);
        mAlertsPage = findViewById(R.id.alertsPage);
        mAlerts = new AlertsPage(this, mAlertsPage, () -> mService);
        mTabs.addTab(mTabs.newTab().setText(R.string.tabRadio).setIcon(R.drawable.ic_stat_ptt));
        mTabs.addTab(mTabs.newTab().setText(R.string.tabAlerts).setIcon(R.drawable.ic_campaign));
        mTabs.addOnTabSelectedListener(new com.google.android.material.tabs.TabLayout.OnTabSelectedListener() {
            @Override
            public void onTabSelected(com.google.android.material.tabs.TabLayout.Tab tab) {
                showTab(tab.getPosition());
            }

            @Override
            public void onTabUnselected(com.google.android.material.tabs.TabLayout.Tab tab) {
            }

            @Override
            public void onTabReselected(com.google.android.material.tabs.TabLayout.Tab tab) {
            }
        });
        setupTabs(savedInstanceState != null ? savedInstanceState.getInt(STATE_TAB, TAB_RADIO) : TAB_RADIO);
        getOnBackPressedDispatcher().addCallback(this, new androidx.activity.OnBackPressedCallback(true) {
            @Override
            public void handleOnBackPressed() {
                if (currentTab() == TAB_ALERTS) {
                    mTabs.selectTab(mTabs.getTabAt(TAB_RADIO));
                } else {
                    setEnabled(false);
                    getOnBackPressedDispatcher().onBackPressed();
                    setEnabled(true);
                }
            }
        });

        mAdapter = new TalkgroupAdapter(tg -> {
            if (mService != null) mService.selectTalkgroup(tg);
        });
        mList.setLayoutManager(new LinearLayoutManager(this));
        mList.setAdapter(mAdapter);

        mPtt.setListener(new PttButtonView.Listener() {
            @Override
            public void onPttDown() {
                if (mService != null) mService.pttDown();
            }

            @Override
            public void onPttUp() {
                if (mService != null) mService.pttUp();
            }
        });
        mEmpty.setOnClickListener(v -> onEmptyClicked());

        mAlertBox = findViewById(R.id.alertBox);
        mAlertButton = findViewById(R.id.alertButton);
        mAlertBanner = findViewById(R.id.alertBanner);
        mAlertTitle = findViewById(R.id.alertBannerTitle);
        mAlertText = findViewById(R.id.alertBannerText);
        // Hold to send, so it can't go off by accident; a tap explains that.
        mAlertButton.setOnClickListener(v ->
                Toast.makeText(this, R.string.alertHoldHint, Toast.LENGTH_SHORT).show());
        mAlertButton.setOnLongClickListener(v -> {
            if (mService == null) return true;
            v.performHapticFeedback(android.view.HapticFeedbackConstants.LONG_PRESS);
            switch (mService.sendAlert()) {
                case SENT: {
                    PttService.Talkgroup tg = mService.getCurrentTalkgroup();
                    Toast.makeText(this, getString(R.string.alertSent, tg != null ? tg.name : ""),
                            Toast.LENGTH_SHORT).show();
                    break;
                }
                case TOO_SOON:
                    Toast.makeText(this, R.string.alertTooSoon, Toast.LENGTH_SHORT).show();
                    break;
                case OFFLINE:
                    Toast.makeText(this, R.string.alertOffline, Toast.LENGTH_SHORT).show();
                    break;
                default:
                    Toast.makeText(this, R.string.alertFailed, Toast.LENGTH_SHORT).show();
            }
            return true;
        });
        findViewById(R.id.alertDismiss).setOnClickListener(v -> {
            if (mService != null) mService.dismissAlert();
        });

        // Volume keys control the stream the radio plays on.
        setVolumeControlStream(Prefs.bool(this, Prefs.BT_AUTO_SCO, false)
                ? AudioManager.STREAM_VOICE_CALL : AudioManager.STREAM_MUSIC);

        ContextCompat.registerReceiver(this, mRestrictionsReceiver,
                new IntentFilter(Intent.ACTION_APPLICATION_RESTRICTIONS_CHANGED),
                ContextCompat.RECEIVER_EXPORTED); // protected system broadcast
        bindService(new Intent(this, PttService.class), mConnection, BIND_AUTO_CREATE);
        requestNeededPermissions();
    }

    @Override
    protected void onSaveInstanceState(@NonNull Bundle out) {
        super.onSaveInstanceState(out);
        out.putBoolean(STATE_AUTO_DONE, mAutoConnectDone);
        out.putInt(STATE_TAB, currentTab());
    }

    @Override
    protected void onResume() {
        super.onResume();
        ManagedConfig.syncSettings(this);
        applyWindowFlags();
        mPtt.setHapticFeedbackEnabled(Prefs.bool(this, Prefs.VIBRATE, true));
        invalidateOptionsMenu();
        render();
        mHandler.post(mTicker);
    }

    @Override
    protected void onPause() {
        mHandler.removeCallbacks(mTicker);
        super.onPause();
    }

    @Override
    protected void onDestroy() {
        try {
            unregisterReceiver(mRestrictionsReceiver);
        } catch (IllegalArgumentException ignored) {
        }
        if (mAlertFlash != null) mAlertFlash.cancel();
        if (mService != null) mService.removeListener(this);
        unbindService(mConnection);
        super.onDestroy();
    }

    private void applyWindowFlags() {
        boolean on = Prefs.bool(this, Prefs.KEEP_SCREEN_ON, false)
                && mService != null && mService.getRadioState() != PttService.RadioState.OFFLINE;
        if (on) getWindow().addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
        else getWindow().clearFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
    }

    // ------------------------------------------------------------------ permissions

    private void requestNeededPermissions() {
        List<String> want = new ArrayList<>();
        want.add(Manifest.permission.RECORD_AUDIO);
        if (Build.VERSION.SDK_INT >= 33) want.add(Manifest.permission.POST_NOTIFICATIONS);
        if (Prefs.bool(this, Prefs.BLE_ENABLED, false) || Prefs.bool(this, Prefs.BT_AUTO_SCO, false)) {
            for (String p : BlePttClient.requiredPermissions()) want.add(p);
        }
        List<String> missing = new ArrayList<>();
        for (String p : want) {
            if (ContextCompat.checkSelfPermission(this, p) != PackageManager.PERMISSION_GRANTED) missing.add(p);
        }
        if (!missing.isEmpty()) {
            mPermissionsAsked = true;
            ActivityCompat.requestPermissions(this, missing.toArray(new String[0]), REQ_PERMISSIONS);
        }
    }

    private boolean hasMic() {
        return ContextCompat.checkSelfPermission(this, Manifest.permission.RECORD_AUDIO)
                == PackageManager.PERMISSION_GRANTED;
    }

    @Override
    public void onRequestPermissionsResult(int requestCode, @NonNull String[] permissions, @NonNull int[] results) {
        super.onRequestPermissionsResult(requestCode, permissions, results);
        mPermissionsAsked = false;
        if (!hasMic()) {
            Toast.makeText(this, R.string.needMic, Toast.LENGTH_LONG).show();
        }
        maybeAutoConnect();
    }

    // ------------------------------------------------------------------ connecting

    private void maybeAutoConnect() {
        if (mAutoConnectDone || mService == null || mPermissionsAsked) return;
        if (mService.getRadioState() != PttService.RadioState.OFFLINE) {
            mAutoConnectDone = true;
            return;
        }
        if (!ManagedConfig.isManaged(this) && !Prefs.bool(this, Prefs.NAME_CONFIRMED, false)) {
            askName(this::maybeAutoConnect);
            return;
        }
        mAutoConnectDone = true;
        ServerEntry s = ServerStore.autoConnectServer(this);
        if (s != null) {
            connectTo(s);
        } else if (ServerStore.all(this).isEmpty()) {
            if (ManagedConfig.allowUserServers(this)) ServersDialog.edit(this, null, this::connectTo);
        } else {
            showServers();
        }
    }

    void connectTo(ServerEntry s) {
        if (!hasMic()) {
            requestNeededPermissions();
            Toast.makeText(this, R.string.needMic, Toast.LENGTH_LONG).show();
            return;
        }
        PttService.connect(this, s);
    }

    private void showServers() {
        ServersDialog.show(this, this::connectTo);
    }

    private void onEmptyClicked() {
        if (mService == null) return;
        switch (mService.getRadioState()) {
            case OFFLINE:
                ServerEntry last = mService.getServerEntry();
                if (last == null) last = ServerStore.autoConnectServer(this);
                if (last != null) connectTo(ServerStore.find(this, last.id) != null ? ServerStore.find(this, last.id) : last);
                else showServers();
                break;
            case RECONNECTING:
                mService.reconnectNow();
                break;
            default:
                break;
        }
    }

    void askName(Runnable then) {
        EditText input = new EditText(this);
        input.setInputType(InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_FLAG_CAP_WORDS);
        input.setSingleLine(true);
        input.setText(Prefs.username(this));
        input.setSelectAllOnFocus(true);
        int pad = (int) (20 * getResources().getDisplayMetrics().density);
        FrameLayout box = new FrameLayout(this);
        box.setPadding(pad, pad / 2, pad, 0);
        box.addView(input);
        new MaterialAlertDialogBuilder(this)
                .setTitle(R.string.nameTitle)
                .setMessage(R.string.nameMessage)
                .setView(box)
                .setCancelable(false)
                .setPositiveButton(android.R.string.ok, (d, w) -> {
                    String name = input.getText().toString().trim();
                    if (!name.isEmpty()) Prefs.get(this).edit().putString(Prefs.USERNAME, name).apply();
                    Prefs.get(this).edit().putBoolean(Prefs.NAME_CONFIRMED, true).apply();
                    if (then != null) then.run();
                })
                .show();
    }

    // ------------------------------------------------------------------ service callbacks

    @Override
    public void onRadioStateChanged() {
        render();
        applyWindowFlags();
    }

    @Override
    public void onUntrustedServer(X509Certificate cert) {
        if (mCertDialogShown || isFinishing()) return;
        mCertDialogShown = true;
        String info = getString(R.string.certInfo, cert.getSubjectX500Principal().getName(),
                cert.getNotAfter().toString(), TrustStore.fingerprint(cert));
        new MaterialAlertDialogBuilder(this)
                .setTitle(R.string.certTitle)
                .setMessage(info)
                .setPositiveButton(R.string.certTrust, (d, w) -> {
                    try {
                        TrustStore.add(this, cert);
                        ServerEntry e = mService != null ? mService.getServerEntry() : null;
                        if (e != null) connectTo(e);
                    } catch (Exception ex) {
                        Toast.makeText(this, ex.getMessage(), Toast.LENGTH_LONG).show();
                    }
                })
                .setNegativeButton(android.R.string.cancel, (d, w) -> {
                    if (mService != null) mService.userDisconnect();
                })
                .setOnDismissListener(d -> mCertDialogShown = false)
                .show();
    }

    @Override
    public void onRadioMessage(String message) {
        Toast.makeText(this, message, Toast.LENGTH_SHORT).show();
    }

    // ------------------------------------------------------------------ rendering

    private void render() {
        PttService s = mService;
        PttService.RadioState state = s == null ? PttService.RadioState.OFFLINE : s.getRadioState();
        ServerEntry entry = s == null ? null : s.getServerEntry();

        mToolbar.setTitle(entry != null ? entry.displayName() : getString(R.string.app_name));
        // Volume keys control the stream the radio is playing on right now.
        if (s != null) {
            setVolumeControlStream(s.isVoiceCallAudio() ? AudioManager.STREAM_VOICE_CALL : AudioManager.STREAM_MUSIC);
        }
        int stateText;
        int stateBg;
        switch (state) {
            case ONLINE:
                stateText = R.string.stateOnline;
                stateBg = R.drawable.badge_active;
                break;
            case CONNECTING:
                stateText = R.string.stateConnecting;
                stateBg = R.drawable.badge_wait;
                break;
            case RECONNECTING:
                stateText = R.string.stateReconnecting;
                stateBg = R.drawable.badge_wait;
                break;
            default:
                stateText = R.string.stateOffline;
                stateBg = R.drawable.badge_offline;
        }
        mToolbar.setSubtitle(getString(stateText) + " · " + Prefs.username(this));

        boolean online = state == PttService.RadioState.ONLINE;
        boolean tx = online && s.isSelfTalking();
        String talker = online ? s.getCurrentTalker() : null;
        boolean rx = !tx && talker != null;

        // Talkgroup list
        List<PttService.Talkgroup> tgs = online ? s.getTalkgroups() : new ArrayList<>();
        PttService.Talkgroup current = online ? s.getCurrentTalkgroup() : null;
        int prevIndex = mAdapter.indexOfCurrent();
        mAdapter.update(tgs, current == null ? Integer.MIN_VALUE : current.id, tx ? 2 : rx ? 1 : 0);
        int idx = mAdapter.indexOfCurrent();
        if (idx >= 0 && idx != prevIndex) mList.scrollToPosition(idx);
        mList.setVisibility(tgs.isEmpty() ? View.GONE : View.VISIBLE);
        mEmpty.setVisibility(tgs.isEmpty() ? View.VISIBLE : View.GONE);
        if (tgs.isEmpty()) {
            String err = s != null ? s.getLastError() : null;
            if (state == PttService.RadioState.OFFLINE) {
                mEmpty.setText(TextUtils.isEmpty(err) ? getString(R.string.emptyOffline)
                        : getString(R.string.emptyError, err));
            } else if (state == PttService.RadioState.RECONNECTING) {
                mEmpty.setText(TextUtils.isEmpty(err) ? getString(R.string.stateReconnecting)
                        : getString(R.string.emptyReconnecting, err));
            } else if (state == PttService.RadioState.CONNECTING) {
                mEmpty.setText(R.string.stateConnecting);
            } else {
                mEmpty.setText(R.string.emptyNoTalkgroups);
            }
        }

        // LCD
        mLcdTalkgroup.setText(current != null ? current.name : "—");
        if (tx) {
            mLcdState.setText(R.string.badgeTx);
            mLcdState.setBackgroundResource(R.drawable.badge_tx);
            mLcdTalkerLabel.setText(R.string.lcdTransmitting);
            mLcdTalker.setText(Prefs.username(this));
            mLcdTalker.setTextColor(ContextCompat.getColor(this, R.color.tx));
        } else if (rx) {
            mLcdState.setText(R.string.badgeRx);
            mLcdState.setBackgroundResource(R.drawable.badge_rx);
            mLcdTalkerLabel.setText(s.getReceivingCount() > 1
                    ? getString(R.string.lcdTalkingMany, s.getReceivingCount()) : getString(R.string.lcdTalking));
            mLcdTalker.setText(talker);
            mLcdTalker.setTextColor(ContextCompat.getColor(this, R.color.rx));
        } else {
            mLcdState.setText(stateText);
            mLcdState.setBackgroundResource(stateBg);
            mLcdTalkerLabel.setText(R.string.lcdTalking);
            mLcdTalker.setText(online ? getString(R.string.lcdNobody) : "—");
            mLcdTalker.setTextColor(ContextCompat.getColor(this, R.color.textMuted));
        }
        renderLastTalker();

        // Alerts
        mAlertBox.setVisibility(Prefs.bool(this, Prefs.ALERT_ENABLED, true) ? View.VISIBLE : View.GONE);
        mAlertButton.setEnabled(online);
        mAlertBox.setAlpha(online ? 1f : 0.45f);
        renderAlert(s == null ? null : s.getActiveAlert());
        mAlerts.render(s, online);
        renderBadge();

        // PTT button
        mPtt.setEnabled(online);
        mPtt.setMode(!online ? PttButtonView.Mode.OFFLINE : tx ? PttButtonView.Mode.TRANSMIT
                : rx ? PttButtonView.Mode.RECEIVE : PttButtonView.Mode.IDLE);
        invalidateOptionsMenu();
    }

    private void renderAlert(PttService.Alert a) {
        if (a == null) {
            mAlertBanner.setVisibility(View.GONE);
            if (mAlertFlash != null) {
                mAlertFlash.cancel();
                mAlertFlash = null;
            }
            return;
        }
        mAlertBanner.setVisibility(View.VISIBLE);
        boolean alarm = a.level == me.radiomesh.ptt.alerts.AlertMessage.Level.ALARM;
        mAlertTitle.setText(getString(alarm ? R.string.alertFrom : R.string.noticeFrom, a.from));
        String when = DateUtils.formatDateTime(this, a.time, DateUtils.FORMAT_SHOW_TIME);
        String where = a.talkgroup != null ? getString(R.string.alertWhere, a.talkgroup, when) : when;
        mAlertText.setText(TextUtils.isEmpty(a.text) ? where : a.text + "\n" + where);
        if (a.time != mShownAlertTime) {
            mShownAlertTime = a.time;
            if (alarm && Build.VERSION.SDK_INT >= 27) setTurnScreenOn(true); // wake the screen for alarms
        }
        if (!alarm) {
            if (mAlertFlash != null) {
                mAlertFlash.cancel();
                mAlertFlash = null;
            }
            mAlertBanner.getBackground().mutate().setTint(ContextCompat.getColor(this, R.color.accentDark));
            return;
        }
        if (mAlertFlash == null) {
            int red = ContextCompat.getColor(this, R.color.tx);
            int dark = 0xFF6E1010;
            mAlertFlash = android.animation.ValueAnimator.ofArgb(red, dark);
            mAlertFlash.setDuration(450);
            mAlertFlash.setRepeatMode(android.animation.ValueAnimator.REVERSE);
            mAlertFlash.setRepeatCount(android.animation.ValueAnimator.INFINITE);
            mAlertFlash.addUpdateListener(an -> mAlertBanner.getBackground().mutate()
                    .setTint((int) an.getAnimatedValue()));
            mAlertFlash.start();
        }
    }

    // ------------------------------------------------------------------ tabs

    private int currentTab() {
        return mAlertsPage.getVisibility() == View.VISIBLE ? TAB_ALERTS : TAB_RADIO;
    }

    /** Shows the tab bar only if the Alerts tab is enabled (MDM alerts_tab). */
    private void setupTabs(int tab) {
        boolean alertsTab = Prefs.bool(this, Prefs.ALERTS_TAB, true);
        mTabs.setVisibility(alertsTab ? View.VISIBLE : View.GONE);
        if (!alertsTab) tab = TAB_RADIO;
        com.google.android.material.tabs.TabLayout.Tab t = mTabs.getTabAt(tab);
        if (t != null && !t.isSelected()) mTabs.selectTab(t);
        showTab(tab);
    }

    private void showTab(int tab) {
        mRadioPage.setVisibility(tab == TAB_RADIO ? View.VISIBLE : View.GONE);
        mAlertsPage.setVisibility(tab == TAB_ALERTS ? View.VISIBLE : View.GONE);
        if (tab == TAB_ALERTS) {
            if (mService != null) mService.markRead();
        } else {
            android.view.inputmethod.InputMethodManager imm =
                    (android.view.inputmethod.InputMethodManager) getSystemService(INPUT_METHOD_SERVICE);
            if (imm != null) imm.hideSoftInputFromWindow(mAlertsPage.getWindowToken(), 0);
        }
        renderBadge();
    }

    private void renderBadge() {
        com.google.android.material.tabs.TabLayout.Tab t = mTabs.getTabAt(TAB_ALERTS);
        if (t == null) return;
        int unread = mService != null ? mService.getUnreadCount() : 0;
        if (currentTab() == TAB_ALERTS && unread > 0 && mService != null) {
            mService.markRead(); // seen while open
            unread = 0;
        }
        if (unread > 0) {
            com.google.android.material.badge.BadgeDrawable b = t.getOrCreateBadge();
            b.setNumber(unread);
            b.setBackgroundColor(ContextCompat.getColor(this, R.color.tx));
            b.setVisible(true);
        } else if (t.getBadge() != null) {
            t.getBadge().setVisible(false);
        }
    }

    private void renderLastTalker() {
        PttService s = mService;
        if (s == null || s.getLastTalker() == null) {
            mLcdLast.setText(R.string.lcdLastNone);
            return;
        }
        CharSequence ago = DateUtils.getRelativeTimeSpanString(s.getLastTalkerTime(),
                System.currentTimeMillis(), DateUtils.SECOND_IN_MILLIS, DateUtils.FORMAT_ABBREV_RELATIVE);
        String when = DateUtils.formatDateTime(this, s.getLastTalkerTime(), DateUtils.FORMAT_SHOW_TIME);
        mLcdLast.setText(getString(R.string.lcdLast, s.getLastTalker(), when, ago));
    }

    // ------------------------------------------------------------------ menu

    @Override
    public boolean onCreateOptionsMenu(Menu menu) {
        getMenuInflater().inflate(R.menu.main, menu);
        return true;
    }

    @Override
    public boolean onPrepareOptionsMenu(Menu menu) {
        boolean offline = mService == null || mService.getRadioState() == PttService.RadioState.OFFLINE;
        menu.findItem(R.id.menuConnect).setVisible(offline);
        menu.findItem(R.id.menuDisconnect).setVisible(!offline);
        menu.findItem(R.id.menuSettings).setVisible(!ManagedConfig.hideSettings(this));
        return super.onPrepareOptionsMenu(menu);
    }

    @Override
    public boolean onOptionsItemSelected(@NonNull MenuItem item) {
        int id = item.getItemId();
        if (id == R.id.menuServers) {
            showServers();
            return true;
        } else if (id == R.id.menuConnect) {
            onEmptyClicked();
            return true;
        } else if (id == R.id.menuDisconnect) {
            if (mService != null) mService.userDisconnect();
            return true;
        } else if (id == R.id.menuSettings) {
            startActivity(new Intent(this, SettingsActivity.class));
            return true;
        }
        return super.onOptionsItemSelected(item);
    }

    // ------------------------------------------------------------------ hardware PTT key

    @Override
    public boolean dispatchKeyEvent(KeyEvent event) {
        if (mService != null && PttService.isEmergencyKey(this, event.getKeyCode())) {
            if (event.getAction() == KeyEvent.ACTION_DOWN && event.getRepeatCount() == 0) {
                mService.emergencyKey(true);
            } else if (event.getAction() == KeyEvent.ACTION_UP) {
                mService.emergencyKey(false);
            }
            return true;
        }
        int key = Prefs.integer(this, Prefs.TALK_KEY, -1);
        if (key > 0 && event.getKeyCode() == key && mService != null) {
            if (event.getAction() == KeyEvent.ACTION_DOWN && event.getRepeatCount() == 0) {
                mService.hardKey(true);
            } else if (event.getAction() == KeyEvent.ACTION_UP) {
                mService.hardKey(false);
            }
            return true;
        }
        return super.dispatchKeyEvent(event);
    }
}
