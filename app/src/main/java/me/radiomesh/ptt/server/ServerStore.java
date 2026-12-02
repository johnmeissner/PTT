/*
 * Radiomesh PTT — GPLv3 or later, see LICENSE.
 */

package me.radiomesh.ptt.server;

import android.content.Context;
import android.content.SharedPreferences;
import android.util.Log;

import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;

import java.util.ArrayList;
import java.util.List;

import me.radiomesh.ptt.Prefs;
import me.radiomesh.ptt.managed.ManagedConfig;

/**
 * Server list = servers from the MDM policy (read live, never edited locally) followed by the
 * user's own servers (stored as JSON), unless the policy sets allow_user_servers = false.
 */
public final class ServerStore {
    private static final String TAG = "ServerStore";
    private static final String PREFS = "servers";
    private static final String KEY_LIST = "user_servers";
    private static final String KEY_NEXT_ID = "next_id";

    private ServerStore() {
    }

    private static SharedPreferences prefs(Context c) {
        return c.getSharedPreferences(PREFS, Context.MODE_PRIVATE);
    }

    public static List<ServerEntry> all(Context c) {
        List<ServerEntry> out = new ArrayList<>(ManagedConfig.readServers(c));
        if (ManagedConfig.allowUserServers(c)) {
            out.addAll(userServers(c));
        }
        return out;
    }

    public static ServerEntry find(Context c, long id) {
        for (ServerEntry s : all(c)) {
            if (s.id == id) return s;
        }
        return null;
    }

    /**
     * The server to connect to automatically at start: the first managed server with
     * auto_connect, otherwise (if enabled) the server used last.
     */
    public static ServerEntry autoConnectServer(Context c) {
        for (ServerEntry s : ManagedConfig.readServers(c)) {
            if (s.autoConnect) return s;
        }
        if (Prefs.bool(c, Prefs.AUTO_CONNECT_LAST, true)) {
            long last = Prefs.get(c).getLong(Prefs.LAST_SERVER_ID, Long.MIN_VALUE);
            if (last != Long.MIN_VALUE) return find(c, last);
        }
        return null;
    }

    public static List<ServerEntry> userServers(Context c) {
        List<ServerEntry> out = new ArrayList<>();
        try {
            JSONArray arr = new JSONArray(prefs(c).getString(KEY_LIST, "[]"));
            for (int i = 0; i < arr.length(); i++) {
                JSONObject o = arr.getJSONObject(i);
                ServerEntry s = new ServerEntry();
                s.id = o.getLong("id");
                s.name = o.optString("name", "");
                s.host = o.optString("host", "");
                s.port = o.optInt("port", ServerEntry.DEFAULT_PORT);
                s.username = o.optString("username", "");
                s.password = o.optString("password", "");
                out.add(s);
            }
        } catch (JSONException e) {
            Log.w(TAG, "Corrupt server list", e);
        }
        return out;
    }

    private static void writeUserServers(Context c, List<ServerEntry> list) {
        JSONArray arr = new JSONArray();
        try {
            for (ServerEntry s : list) {
                JSONObject o = new JSONObject();
                o.put("id", s.id);
                o.put("name", s.name);
                o.put("host", s.host);
                o.put("port", s.port);
                o.put("username", s.username);
                o.put("password", s.password);
                arr.put(o);
            }
        } catch (JSONException e) {
            Log.w(TAG, e);
        }
        prefs(c).edit().putString(KEY_LIST, arr.toString()).apply();
    }

    /** Adds (id <= 0) or updates a user server. */
    public static ServerEntry saveUserServer(Context c, ServerEntry s) {
        List<ServerEntry> list = userServers(c);
        if (s.id <= 0) {
            long next = prefs(c).getLong(KEY_NEXT_ID, 1);
            s.id = next;
            prefs(c).edit().putLong(KEY_NEXT_ID, next + 1).apply();
            list.add(s);
        } else {
            for (int i = 0; i < list.size(); i++) {
                if (list.get(i).id == s.id) list.set(i, s);
            }
        }
        writeUserServers(c, list);
        return s;
    }

    public static void deleteUserServer(Context c, long id) {
        List<ServerEntry> list = userServers(c);
        List<ServerEntry> keep = new ArrayList<>();
        for (ServerEntry s : list) {
            if (s.id != id) keep.add(s);
        }
        writeUserServers(c, keep);
    }
}
