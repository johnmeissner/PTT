/*
 * Radiomesh PTT — GPLv3 or later, see LICENSE.
 */

package me.radiomesh.ptt.alerts;

import android.text.Html;
import android.text.TextUtils;

import java.net.URLDecoder;
import java.net.URLEncoder;
import java.security.SecureRandom;
import java.util.Locale;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

/**
 * Alert wire format: an ordinary Mumble channel text message, so every Mumble client shows it,
 * with a hidden marker that Radiomesh PTT recognises:
 *
 * <pre>
 * &lt;!--rmptt:alarm:v1;from=Unit%207;id=3fa9c2--&gt;&lt;b&gt;&lt;span style="color:#e53935"&gt;🚨 ALERT:&lt;/span&gt; Need assistance&lt;/b&gt;
 * </pre>
 *
 * The marker survives the radiomesh text bridge (which relays the original HTML from its own bot
 * and prefixes the sender), so the real sender comes from {@code from}, and {@code id} lets
 * receivers drop duplicates. If a relay strips comments, the visible "🚨 ALERT:" / "📢 NOTICE:"
 * prefix is recognised instead.
 */
public final class AlertMessage {
    public enum Level {
        /** Looping alarm until acknowledged (or the configured time runs out). */
        ALARM,
        /** One chime and a notification. */
        NOTICE,
        /** Any other text message: shown in the history, no sound. */
        TEXT;

        public static Level parse(String s, Level def) {
            if (s == null) return def;
            switch (s.trim().toLowerCase(Locale.ROOT)) {
                case "alarm":
                case "alert":
                case "emergency":
                    return ALARM;
                case "notice":
                case "notify":
                case "chime":
                    return NOTICE;
                case "text":
                case "message":
                case "silent":
                    return TEXT;
                default:
                    return def;
            }
        }
    }

    private static final Pattern MARKER = Pattern.compile("<!--\\s*rmptt:(alarm|notice|text):v1;([^>]*?)\\s*-->");
    private static final String ALARM_PREFIX = "🚨 ALERT:";   // 🚨
    private static final String NOTICE_PREFIX = "📢 NOTICE:"; // 📢
    private static final SecureRandom RANDOM = new SecureRandom();
    /** Format sent by Radiomesh PTT 1.0.16: "🚨 ALERT from NAME [ptt-alert]". */
    private static final String LEGACY_MARKER = "[ptt-alert]";
    private static final Pattern LEGACY_FROM = Pattern.compile("ALERT from (.+?)\\s*\\[ptt-alert\\]",
            Pattern.CASE_INSENSITIVE);

    public final Level level;
    /** The alert text, without prefix or markup. */
    public final String text;
    /** Original sender (from the marker) or the Mumble user who sent it. */
    public final String from;
    /** Unique id from the marker, or null for unmarked messages. */
    public final String id;

    public AlertMessage(Level level, String text, String from, String id) {
        this.level = level;
        this.text = text;
        this.from = from;
        this.id = id;
    }

    public static String newId() {
        return String.format(Locale.ROOT, "%08x", RANDOM.nextInt());
    }

    /** HTML to send for an alert or notice. */
    public static String format(Level level, String text, String from, String id) {
        String esc = TextUtils.htmlEncode(text.trim()).replace("\n", "<br/>");
        String marker = "<!--rmptt:" + level.name().toLowerCase(Locale.ROOT) + ":v1;from="
                + enc(from) + ";id=" + id + "-->";
        switch (level) {
            case ALARM:
                return marker + "<b><span style=\"color:#e53935\">" + ALARM_PREFIX + "</span> " + esc + "</b>";
            case NOTICE:
                return marker + "<b><span style=\"color:#ff8f00\">" + NOTICE_PREFIX + "</span></b> " + esc;
            default:
                return marker + esc;
        }
    }

    /** Parses any incoming channel text message. Never returns null. */
    public static AlertMessage parse(String html, String actorName) {
        if (html == null) html = "";
        Matcher m = MARKER.matcher(html);
        Level level = Level.TEXT;
        String from = actorName;
        String id = null;
        if (m.find()) {
            level = Level.parse(m.group(1), Level.TEXT);
            for (String kv : m.group(2).split(";")) {
                int eq = kv.indexOf('=');
                if (eq <= 0) continue;
                String k = kv.substring(0, eq).trim(), v = kv.substring(eq + 1).trim();
                if (k.equals("from") && !v.isEmpty()) from = dec(v);
                else if (k.equals("id") && v.matches("[0-9a-fA-F]{4,32}")) id = v.toLowerCase(Locale.ROOT);
            }
        }
        String plain = toPlain(html.replaceAll("<!--.*?-->", ""));
        if (level == Level.TEXT && plain.toLowerCase(Locale.ROOT).contains(LEGACY_MARKER)) {
            Matcher lm = LEGACY_FROM.matcher(plain.replace('\u00A0', ' '));
            if (lm.find()) from = lm.group(1).trim();
            return new AlertMessage(Level.ALARM, "", from, null);
        }
        int idx;
        if ((idx = plain.indexOf(ALARM_PREFIX)) >= 0) {
            if (level == Level.TEXT) level = Level.ALARM;
            plain = plain.substring(idx + ALARM_PREFIX.length());
        } else if ((idx = plain.indexOf(NOTICE_PREFIX)) >= 0) {
            if (level == Level.TEXT) level = Level.NOTICE;
            plain = plain.substring(idx + NOTICE_PREFIX.length());
        }
        return new AlertMessage(level, plain.trim(), from, id);
    }

    private static String toPlain(String html) {
        String s = Html.fromHtml(html, Html.FROM_HTML_MODE_LEGACY).toString();
        return s.replace('￼', ' ').trim(); // drop inline-image placeholders
    }

    private static String enc(String s) {
        try {
            return URLEncoder.encode(s == null ? "" : s, "UTF-8").replace("+", "%20");
        } catch (Exception e) {
            return "";
        }
    }

    private static String dec(String s) {
        try {
            return URLDecoder.decode(s, "UTF-8");
        } catch (Exception e) {
            return s;
        }
    }
}
