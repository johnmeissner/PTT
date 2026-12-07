#!/bin/bash
# Emulator smoke test for Radiomesh PTT against a real Mumble server (service container).
# Produces screenshots + UI dumps in smoke-out/ and fails on crashes or missing behaviour.
set -u
PKG=me.radiomesh.ptt.mdm
OUT=smoke-out
mkdir -p "$OUT"
APK=$(find apk -name '*-mdm-*.apk' | head -1)
echo "APK: $APK"
adb install -r -g "$APK" || exit 1
FAILS=0
fail() { echo "FAIL: $*" | tee -a "$OUT/result.txt"; FAILS=$((FAILS+1)); }
pass() { echo "PASS: $*" | tee -a "$OUT/result.txt"; }

# Pre-seed a user server + name (as root; the app has never run yet).
adb root >/dev/null 2>&1; sleep 3; adb wait-for-device
DIR=/data/data/$PKG/shared_prefs
adb shell "mkdir -p $DIR"
cat > "$OUT/prefs.xml" <<XML
<?xml version='1.0' encoding='utf-8' standalone='yes' ?>
<map>
    <string name="defaultUsername">Unit 7</string>
    <boolean name="name_confirmed" value="true" />
    <long name="last_server_id" value="1" />
</map>
XML
cat > "$OUT/servers.xml" <<XML
<?xml version='1.0' encoding='utf-8' standalone='yes' ?>
<map>
    <string name="user_servers">[{&quot;id&quot;:1,&quot;name&quot;:&quot;CI Mumble&quot;,&quot;host&quot;:&quot;10.0.2.2&quot;,&quot;port&quot;:64738,&quot;username&quot;:&quot;&quot;,&quot;password&quot;:&quot;&quot;},{&quot;id&quot;:2,&quot;name&quot;:&quot;CI Mumble 14&quot;,&quot;host&quot;:&quot;10.0.2.2&quot;,&quot;port&quot;:64739,&quot;username&quot;:&quot;&quot;,&quot;password&quot;:&quot;&quot;}]</string>
    <long name="next_id" value="3" />
</map>
XML
adb push "$OUT/prefs.xml" $DIR/${PKG}_preferences.xml >/dev/null
adb push "$OUT/servers.xml" $DIR/servers.xml >/dev/null
adb shell "chown -R \$(stat -c %u:%g /data/data/$PKG) $DIR && chmod 771 $DIR && chmod 660 $DIR/*.xml && restorecon -R $DIR"
adb shell pm grant $PKG android.permission.RECORD_AUDIO
adb shell pm grant $PKG android.permission.POST_NOTIFICATIONS 2>/dev/null
adb logcat -c

dump() { adb shell uiautomator dump /sdcard/ui.xml >/dev/null 2>&1; adb pull /sdcard/ui.xml "$OUT/$1.xml" >/dev/null 2>&1; }
shot() { adb exec-out screencap -p > "$OUT/$1.png" 2>/dev/null; }
# text of view with resource id
idtext() { python3 - "$OUT/$1.xml" "$PKG:id/$2" <<'PY'
import sys, xml.etree.ElementTree as ET
try: r=ET.parse(sys.argv[1]).getroot()
except Exception: sys.exit(0)
for n in r.iter('node'):
    if n.get('resource-id')==sys.argv[2]: print(n.get('text') or ''); break
PY
}
# center of a node by text or resource id
center() { python3 - "$OUT/$1.xml" "$2" <<'PY'
import sys, re, xml.etree.ElementTree as ET
try: r=ET.parse(sys.argv[1]).getroot()
except Exception: sys.exit(1)
want=sys.argv[2].lower()
for n in r.iter('node'):
    t=(n.get('text') or n.get('content-desc') or '').strip().lower()
    if t==want or n.get('resource-id','').lower().endswith(':id/'+want):
        x1,y1,x2,y2=map(int,re.findall(r'\d+',n.get('bounds'))); print((x1+x2)//2,(y1+y2)//2); sys.exit(0)
sys.exit(1)
PY
}
tap() { local c; c=$(center "$1" "$2") && { echo "tap $2 @ $c"; adb shell input tap $c; }; }
# tap the first node whose text contains $2
tapc() { local c; c=$(python3 - "$OUT/$1.xml" "$2" <<'PY'
import sys, re, xml.etree.ElementTree as ET
try: r=ET.parse(sys.argv[1]).getroot()
except Exception: sys.exit(1)
for n in r.iter('node'):
    if sys.argv[2].lower() in (n.get('text') or '').lower():
        x1,y1,x2,y2=map(int,re.findall(r'\d+',n.get('bounds'))); print((x1+x2)//2,(y1+y2)//2); sys.exit(0)
sys.exit(1)
PY
) && { echo "tap ~$2 @ $c"; adb shell input tap $c; }; }

adb shell am start -W -n $PKG/me.radiomesh.ptt.ui.MainActivity
online=no
for i in $(seq 1 30); do
  sleep 2
  dump step
  for t in "Trust and connect" "Allow" "While using the app"; do tap step "$t" && sleep 2; done
  if ! adb shell pidof $PKG >/dev/null; then fail "process died (step $i)"; break; fi
  grep -q "Online" "$OUT/step.xml" && { online=yes; break; }
done
sleep 2; dump online; shot 1-online
[ "$online" = yes ] && pass "connected (Online)" || fail "did not reach Online"

# Talkgroups listed?
# The list scrolls: look at the top, then scrolled down (small emulator screen).
c=$(center online talkgroups)
if [ -n "$c" ]; then
  set -- $c
  adb shell input swipe $1 $(( $2 + 60 )) $1 $(( $2 - 60 )) 300; sleep 1; dump scrolled
  adb shell input swipe $1 $(( $2 - 60 )) $1 $(( $2 + 60 )) 300; sleep 1
fi
for tg in Local Radio Trunk; do
  grep -q "text=\"$tg\"" "$OUT/online.xml" "$OUT/scrolled.xml" 2>/dev/null && pass "talkgroup $tg listed" || fail "talkgroup $tg missing"
done
dump online

# Switch to Local
tap online "Local"; sleep 3; dump local; shot 2-local
[ "$(idtext local lcdTalkgroup)" = "Local" ] && pass "joined Local" || fail "LCD talkgroup is '$(idtext local lcdTalkgroup)'"

# Hold PTT (a monitor bot in Local reports whether the server delivered our audio)
python3 .github/scripts/mumble_bot.py listen Local 9 > "$OUT/listen.txt" 2>&1 &
LISTEN=$!
sleep 4
c=$(center local ptt)
if [ -n "$c" ]; then
  adb shell input motionevent DOWN $c; sleep 2.5; dump tx; shot 3-transmitting
  adb shell input motionevent UP $c; sleep 1.5; dump after-tx
  [ "$(idtext tx lcdState)" = "TX" ] && pass "PTT transmits (TX shown)" || fail "TX not shown while PTT held (state '$(idtext tx lcdState)')"
  [ "$(idtext after-tx lcdState)" != "TX" ] && pass "PTT release stops TX" || fail "still TX after release"
else
  fail "PTT button not found"
fi
wait $LISTEN; echo "--- monitor bot:"; cat "$OUT/listen.txt"
grep -q "Unit 7" "$OUT/listen.txt" && pass "server received our transmission" || fail "monitor bot heard nothing from Unit 7"

# Someone else talks in Local. $1 = label. A monitor bot listens too (bot-to-bot sanity check).
rx_test() {
  local label=$1
  python3 .github/scripts/mumble_bot.py listen Local 12 > "$OUT/listen-$label.txt" 2>&1 &
  local MON=$!
  sleep 2
  BOT_DEBUG=1 python3 .github/scripts/mumble_bot.py talk Local 5 > "$OUT/bot-$label.txt" 2>&1 &
  local BOT=$!
  local seen=no
  for i in $(seq 1 14); do
    sleep 0.7; dump rx-$label
    if [ "$(idtext rx-$label lcdTalker)" = "Dispatch" ]; then seen=yes; shot 4-receiving-$label; break; fi
  done
  [ "$seen" = yes ] || shot 4-receiving-$label
  wait $BOT; wait $MON
  echo "--- talker bot ($label):"; grep -v "audio packet to send" "$OUT/bot-$label.txt" | grep -vi "ping" | tail -25
  echo "audio packets sent: $(grep -c 'audio packet to send' "$OUT/bot-$label.txt")"
  echo "--- monitor bot ($label):"; cat "$OUT/listen-$label.txt"
  grep -q "Dispatch" "$OUT/listen-$label.txt" && pass "[$label] bot-to-bot audio works" || fail "[$label] monitor didn't hear Dispatch"
  [ "$seen" = yes ] && pass "[$label] current talker shows Dispatch" || fail "[$label] current talker not shown (lcdTalker '$(idtext rx-$label lcdTalker)')"
  sleep 2; dump last-$label; shot 5-last-talker-$label
  idtext last-$label lcdLast | grep -q "Dispatch" && pass "[$label] last talker shows Dispatch" || fail "[$label] last talker '$(idtext last-$label lcdLast)'"
}
# Alerts: send one (a monitor bot must receive it) and receive one (banner + dismiss).
python3 .github/scripts/mumble_bot.py listen Local 8 > "$OUT/listen-alert.txt" 2>&1 &
LISTEN=$!
sleep 3; dump alert
c=$(center alert alertButton)
if [ -n "$c" ]; then
  adb shell input swipe $c $c 1300   # long press
  sleep 1; shot 3b-alert-sent
else
  fail "alert button not found"
fi
wait $LISTEN; echo "--- monitor bot (alert):"; cat "$OUT/listen-alert.txt"
grep -q "rmptt:alarm:v1;from=Unit%207" "$OUT/listen-alert.txt" && pass "alert sent to the talkgroup" || fail "monitor bot didn't get our alert"
# a 1.0.16-format alert must still set phones off
python3 .github/scripts/mumble_bot.py alert Local > "$OUT/bot-alert.txt" 2>&1
sleep 2; dump alert-rx; shot 3c-alert-received
idtext alert-rx alertBannerTitle | grep -q "ALERT from Dispatch" && pass "incoming alert banner shows Dispatch" || fail "alert banner '$(idtext alert-rx alertBannerTitle)'"
tap alert-rx "Dismiss"; sleep 1; dump alert-dismissed
grep -q "alertBanner" "$OUT/alert-dismissed.xml" && fail "alert banner still shown after Dismiss" || pass "alert dismissed"

# Switch servers through the Servers menu: to the second server and back again.
# $1 = text that identifies the list entry, $2 = expected toolbar title
switch_to() {
  dump menu; tap menu "Servers" || { tap menu "More options"; sleep 1; dump menu; tap menu "Servers"; }
  sleep 2; dump servers; tapc servers "$1"
  local ok=no
  for i in $(seq 1 25); do
    sleep 2; dump switch
    tap switch "Trust and connect" && sleep 2
    grep -q "Online" "$OUT/switch.xml" && grep -q "text=\"$2\"" "$OUT/switch.xml" && { ok=yes; break; }
  done
  [ "$ok" = yes ] && pass "switched to $2" || fail "did not switch to $2"
}
switch_to "10.0.2.2:64739" "CI Mumble 14"; shot 4a-second-server
tap switch "Local"; sleep 3; dump local14
[ "$(idtext local14 lcdTalkgroup)" = "Local" ] && pass "joined Local on second server" || fail "LCD talkgroup '$(idtext local14 lcdTalkgroup)' on second server"
switch_to "CI Mumble"$'\n'"10.0.2.2" "CI Mumble"
sleep 2; dump back
[ "$(idtext back lcdTalkgroup)" = "Local" ] && pass "back on first server, rejoined Local" || fail "after switching back talkgroup is '$(idtext back lcdTalkgroup)'"
rx_test udp

# ---- Battery: screen off -> TCP-only keepalive every 15 s; voice must still arrive, and the
# server must not time us out (its timeout is 30 s). Screen on -> normal keepalive, TX works.
adb logcat -c
adb shell input keyevent KEYCODE_SLEEP; sleep 4
python3 .github/scripts/mumble_bot.py talk Local 4 > "$OUT/bot-screenoff.txt" 2>&1
sleep 40
adb logcat -d > "$OUT/logcat-screenoff.txt"
grep -q "keepalive: low power, TCP every 15 s" "$OUT/logcat-screenoff.txt" \
  && pass "screen off: low-power keepalive" || fail "screen off: low-power keepalive not enabled"
grep -q "RX start: Dispatch" "$OUT/logcat-screenoff.txt" \
  && pass "screen off: incoming voice received" || fail "screen off: Dispatch not received"
grep -qE "PttService.*(Disconnected|Error:)|HumlaService.*Error:" "$OUT/logcat-screenoff.txt" \
  && fail "screen off: connection dropped" || pass "screen off: stayed connected 45 s on 15 s TCP pings"
adb shell input keyevent KEYCODE_WAKEUP; sleep 1; adb shell wm dismiss-keyguard; sleep 2

adb logcat -d > "$OUT/logcat-screenon.txt"
grep -q "keepalive: normal" "$OUT/logcat-screenon.txt" && pass "screen on: normal keepalive" || fail "screen on: keepalive not restored"
dump wake; grep -q "Online" "$OUT/wake.xml" && pass "online after screen-off period" || fail "not online after wake"
python3 .github/scripts/mumble_bot.py listen Local 8 > "$OUT/listen-wake.txt" 2>&1 &
LISTEN=$!
sleep 3
c=$(center wake ptt)
[ -n "$c" ] && { adb shell input motionevent DOWN $c; sleep 2.5; adb shell input motionevent UP $c; }
wait $LISTEN
grep -q "Unit 7" "$OUT/listen-wake.txt" && pass "TX after screen-off period (mic reopened)" || fail "monitor heard nothing after wake"

# ---- Samsung XCover key (key code 1015), sent the way Samsung's framework sends it ----
xcover() { adb shell am broadcast --receiver-foreground -n $PKG/me.radiomesh.ptt.HardKeyReceiver \
  -a com.samsung.android.knox.intent.action.HARD_KEY_REPORT \
  --ei com.samsung.android.knox.intent.extra.KEY_CODE ${2:-1015} \
  --ei com.samsung.android.knox.intent.extra.KEY_REPORT_TYPE $1 >/dev/null; }
xcover 1; sleep 2; dump xc-down; xcover 2; sleep 1.5; dump xc-up
[ "$(idtext xc-down lcdState)" = "TX" ] && pass "XCover key press transmits" || fail "XCover key press: state '$(idtext xc-down lcdState)'"
[ "$(idtext xc-up lcdState)" != "TX" ] && pass "XCover key release stops TX" || fail "still TX after XCover key release"
xcover 1 1079; sleep 1; xcover 2 1079; dump xc-top
[ "$(idtext xc-top lcdState)" != "TX" ] && pass "Top key (1079) doesn't transmit" || fail "Top key transmitted"
# With the screen off (the point of the broadcast): a monitor bot must hear us
adb shell input keyevent KEYCODE_SLEEP; sleep 3
python3 .github/scripts/mumble_bot.py listen Local 8 > "$OUT/listen-xcover.txt" 2>&1 &
LISTEN=$!
sleep 3; xcover 1; sleep 2.5; xcover 2
wait $LISTEN
grep -q "Unit 7" "$OUT/listen-xcover.txt" && pass "XCover key transmits with the screen off" || fail "XCover key with screen off: monitor heard nothing"
adb shell input keyevent KEYCODE_WAKEUP; sleep 1; adb shell wm dismiss-keyguard; sleep 2

# ---- Top key (1079) long press = emergency alarm; short press = nothing (screen off) ----
adb shell input keyevent KEYCODE_SLEEP; sleep 6   # also clears the 5 s alarm rate limit
python3 .github/scripts/mumble_bot.py listen Local 14 > "$OUT/listen-emergency.txt" 2>&1 &
LISTEN=$!
sleep 3
xcover 1 1079; sleep 0.7; xcover 2 1079          # short press
sleep 3
xcover 1 1079; sleep 3; xcover 2 1079            # held 3 s (default threshold 2 s)
wait $LISTEN
n=$(grep -o "rmptt:alarm" "$OUT/listen-emergency.txt" | wc -l)
[ "$n" = 1 ] && pass "Top key held: one emergency alarm sent" || fail "Top key: $n alarms (want 1): $(grep texts "$OUT/listen-emergency.txt")"
grep -q "Emergency" "$OUT/listen-emergency.txt" && pass "emergency alarm text" || fail "emergency text missing"
adb shell input keyevent KEYCODE_WAKEUP; sleep 1; adb shell wm dismiss-keyguard; sleep 2

# Same over TCP only (rules out UDP being dropped by the emulator/Docker NAT in CI).
adb logcat -d > "$OUT/logcat-pretcp.txt"; adb logcat -c; adb shell am force-stop $PKG; sleep 1
adb pull $DIR/${PKG}_preferences.xml "$OUT/prefs-now.xml" >/dev/null
# Also "Use Bluetooth headset audio" with no headset connected: must still use the loudspeaker
sed -i 's#</map>#    <boolean name="forceTcp" value="true" />\n    <boolean name="bt_auto_sco" value="true" />\n</map>#' "$OUT/prefs-now.xml"
adb push "$OUT/prefs-now.xml" $DIR/${PKG}_preferences.xml >/dev/null
adb shell "chown \$(stat -c %u:%g /data/data/$PKG) $DIR/*.xml && chmod 660 $DIR/*.xml && restorecon -R $DIR"
adb shell am start -W -n $PKG/me.radiomesh.ptt.ui.MainActivity >/dev/null
for i in $(seq 1 20); do sleep 2; dump tcp; grep -q "Online" "$OUT/tcp.xml" && break; done
[ "$(idtext tcp lcdTalkgroup)" = "Local" ] && pass "rejoined last talkgroup (Local) after restart" || fail "after restart talkgroup is '$(idtext tcp lcdTalkgroup)'"
rx_test tcp
adb logcat -d > "$OUT/logcat-btaudio.txt"
grep -q "Audio route: loudspeaker" "$OUT/logcat-btaudio.txt" && ! grep -q "Audio route: voice call" "$OUT/logcat-btaudio.txt" \
  && pass "Bluetooth headset audio on, no headset: loudspeaker" || fail "no headset but audio routed as a voice call (earpiece)"
adb shell dumpsys audio > "$OUT/dumpsys-audio.txt" 2>/dev/null || true

# ---- Alerts tab: presets, custom message, receiving notices and plain messages ----
python3 .github/scripts/mumble_bot.py listen Local 45 > "$OUT/listen-tab.txt" 2>&1 &
LT=$!
sleep 3
dump tabs; tap tabs "Alerts"; sleep 2; dump alerts-tab; shot 8-alerts-tab
grep -q 'text="Return to base"' "$OUT/alerts-tab.xml" && pass "preset buttons shown" || fail "preset buttons missing"
tap alerts-tab "Return to base"; sleep 2
tap alerts-tab "Emergency"; sleep 2; dump confirm; shot 8b-confirm
grep -q "Sound the alarm" "$OUT/confirm.xml" && pass "alarm preset asks for confirmation" || fail "no confirmation for alarm preset"
tap confirm "Send"; sleep 2
tap alerts-tab alertsText; sleep 1
adb shell input text "Gate%scode%s4471"; sleep 1; adb shell input keyevent KEYCODE_BACK; sleep 1
dump typed; tap typed "Text"; sleep 1; dump typed; tap typed alertsSend; sleep 2
dump history; shot 8c-history
grep -q "Gate code 4471" "$OUT/history.xml" && pass "custom message in history" || fail "custom message not in history"
python3 .github/scripts/mumble_bot.py say Local notice "Shift change at 1800" > "$OUT/bot-notice.txt" 2>&1
sleep 2; dump notice-rx; shot 8d-notice-received
idtext notice-rx alertBannerTitle | grep -q "NOTICE from Dispatch" && pass "notice banner shows Dispatch" || fail "notice banner '$(idtext notice-rx alertBannerTitle)'"
idtext notice-rx alertBannerText | grep -q "Shift change at 1800" && pass "notice banner shows the message" || fail "notice text '$(idtext notice-rx alertBannerText)'"
tap notice-rx "Dismiss"; sleep 1
python3 .github/scripts/mumble_bot.py say Local text "Radio check" > "$OUT/bot-text.txt" 2>&1
sleep 2; dump text-rx; shot 8e-text-received
grep -q "Radio check" "$OUT/text-rx.xml" && pass "plain message in history" || fail "plain message not in history"
grep -q "alertBanner" "$OUT/text-rx.xml" && fail "plain message raised a banner" || pass "plain message is silent (no banner)"
wait $LT; echo "--- monitor bot (alerts tab):"; cat "$OUT/listen-tab.txt"
grep -q "rmptt:notice:v1;from=Unit%207" "$OUT/listen-tab.txt" && grep -q "All units return to base" "$OUT/listen-tab.txt" \
  && pass "preset notice sent" || fail "preset notice not received by monitor"
grep -q "rmptt:alarm:v1;from=Unit%207" "$OUT/listen-tab.txt" && grep -q "need immediate assistance" "$OUT/listen-tab.txt" \
  && pass "preset alarm sent" || fail "preset alarm not received by monitor"
grep -q "rmptt:text:v1;from=Unit%207" "$OUT/listen-tab.txt" && grep -q "Gate code 4471" "$OUT/listen-tab.txt" \
  && pass "custom text message sent" || fail "custom message not received by monitor"
# Edit quick messages (no MDM alert_buttons in this test): add one through the editor
dump edit0; tap edit0 alertsEdit; sleep 2; dump edit-list; shot 8f-edit-list
grep -q 'text="Need backup"' "$OUT/edit-list.xml" && grep -q "editRowUp" "$OUT/edit-list.xml" \
  && pass "quick-message editor lists the buttons" || fail "quick-message editor didn't open"
tap edit-list "Add"; sleep 2; dump edit-new
tap edit-new abLabel; sleep 1; adb shell input text "Medic"; sleep 1
tap edit-new abText; sleep 1; adb shell input text "Need%sa%smedic"; sleep 1
adb shell input keyevent KEYCODE_BACK; sleep 1
dump edit-new2; tap edit-new2 abLevelText; sleep 1; shot 8g-edit-one; dump edit-new3; tap edit-new3 "Save"; sleep 2
dump edit-list2; grep -q 'text="Medic"' "$OUT/edit-list2.xml" && pass "new quick message saved" || fail "new quick message not in the list"
tap edit-list2 "Done"; sleep 2; dump edited; shot 8h-edited
grep -q 'text="Medic"' "$OUT/edited.xml" && pass "new quick message button on the Alerts tab" || fail "edited button not shown"
dump back-radio; tap back-radio "Radio"; sleep 1

# Rotate for a landscape screenshot, then back
adb shell settings put system accelerometer_rotation 0
adb shell settings put system user_rotation 1; sleep 3; shot 6-landscape
adb shell settings put system user_rotation 0; sleep 2

# Settings screen renders
adb shell am start -n $PKG/me.radiomesh.ptt.ui.SettingsActivity >/dev/null; sleep 3; shot 7-settings
adb shell input keyevent KEYCODE_BACK; sleep 1

adb logcat -d > "$OUT/logcat.txt"
adb logcat -d -b crash > "$OUT/crash.txt"
if grep -q "FATAL EXCEPTION" "$OUT/logcat.txt" "$OUT/crash.txt"; then fail "crash in logcat"; fi
# Microphone closed between transmissions (logcat was cleared mid-run, so check every capture)
cat "$OUT"/logcat*.txt | grep -q "microphone paused" && cat "$OUT"/logcat*.txt | grep -q "microphone resumed" \
  && pass "microphone closed between transmissions" || fail "no microphone pause/resume in logcat"
{
  echo "## Smoke test"
  echo '```'; cat "$OUT/result.txt"; echo '```'
  if grep -q "FATAL EXCEPTION" "$OUT/logcat.txt" "$OUT/crash.txt"; then
    echo "### Crash"; echo '```'; grep -h -A40 "FATAL EXCEPTION" "$OUT/crash.txt" "$OUT/logcat.txt" | head -80; echo '```'
  fi
  echo "### App log (tail)"; echo '```'
  grep -E "PttService|Humla|BluetoothPtt|ManagedConfig|ClientCertificate|AndroidRuntime" "$OUT/logcat.txt" | tail -60
  echo '```'
} >> "${GITHUB_STEP_SUMMARY:-/dev/stdout}"
echo "---- app/audio log ----"
grep -E "PttService|Humla|humla|AudioOutput|AudioInput|AudioTrack|Opus|UDP|BluetoothPtt|AndroidRuntime" "$OUT/logcat.txt" | grep -v AccessibilityNodeInfoDumper | tail -80
echo "failures: $FAILS"
exit $FAILS
