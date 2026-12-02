/*
 * Radiomesh PTT — GPLv3 or later, see LICENSE.
 */

package me.radiomesh.ptt.server;

import android.text.TextUtils;

import java.util.ArrayList;
import java.util.List;

import se.lublin.humla.model.Server;

/** A Mumble server the app can connect to, either pushed by MDM or added by the user. */
public final class ServerEntry {
    public static final int DEFAULT_PORT = 64738;

    public long id;
    public String name;
    public String host;
    public int port = DEFAULT_PORT;
    /** Empty = use the app's username setting. */
    public String username;
    public String password;
    /** Channel names or paths to list as talkgroups, in order. Empty = all channels. */
    public List<String> talkgroups = new ArrayList<>();
    /** Channel to join on first connect (or if the remembered talkgroup is gone). */
    public String defaultChannel;
    public boolean autoConnect;
    public boolean managed;

    public String displayName() {
        return TextUtils.isEmpty(name) ? host : name;
    }

    public Server toHumla(String fallbackUsername) {
        String user = TextUtils.isEmpty(username) ? fallbackUsername : username;
        return new Server(id, displayName(), host, port, user, TextUtils.isEmpty(password) ? "" : password);
    }
}
