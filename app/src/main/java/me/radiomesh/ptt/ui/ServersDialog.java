/*
 * Radiomesh PTT — GPLv3 or later, see LICENSE.
 */

package me.radiomesh.ptt.ui;

import android.app.Activity;
import android.text.TextUtils;
import android.view.LayoutInflater;
import android.view.View;
import android.widget.ArrayAdapter;
import android.widget.EditText;

import androidx.appcompat.app.AlertDialog;

import com.google.android.material.dialog.MaterialAlertDialogBuilder;

import java.util.ArrayList;
import java.util.List;
import java.util.function.Consumer;

import me.radiomesh.ptt.R;
import me.radiomesh.ptt.managed.ManagedConfig;
import me.radiomesh.ptt.server.ServerEntry;
import me.radiomesh.ptt.server.ServerStore;

/** Server picker plus add/edit for the user's own servers. MDM servers can't be edited. */
final class ServersDialog {
    private ServersDialog() {
    }

    static void show(Activity a, Consumer<ServerEntry> onConnect) {
        List<ServerEntry> servers = ServerStore.all(a);
        boolean canAdd = ManagedConfig.allowUserServers(a);
        List<String> labels = new ArrayList<>();
        for (ServerEntry s : servers) {
            labels.add((s.managed ? "🔒 " : "") + s.displayName()
                    + "\n" + s.host + (s.port == ServerEntry.DEFAULT_PORT ? "" : ":" + s.port));
        }
        ArrayAdapter<String> adapter = new ArrayAdapter<>(a, R.layout.item_server, R.id.serverText, labels);
        MaterialAlertDialogBuilder b = new MaterialAlertDialogBuilder(a)
                .setTitle(R.string.serversTitle)
                .setNegativeButton(android.R.string.cancel, null);
        if (servers.isEmpty()) {
            b.setMessage(canAdd ? R.string.serversEmpty : R.string.serversEmptyManaged);
        } else {
            b.setAdapter(adapter, (d, which) -> onConnect.accept(servers.get(which)));
        }
        if (canAdd) {
            b.setPositiveButton(R.string.serverAdd, (d, w) -> edit(a, null, onConnect));
        }
        AlertDialog dialog = b.create();
        dialog.setOnShowListener(d -> {
            if (dialog.getListView() == null) return;
            dialog.getListView().setOnItemLongClickListener((parent, view, pos, id) -> {
                ServerEntry s = servers.get(pos);
                if (s.managed) return true;
                dialog.dismiss();
                new MaterialAlertDialogBuilder(a)
                        .setTitle(s.displayName())
                        .setItems(new CharSequence[]{a.getString(R.string.serverEdit), a.getString(R.string.serverDelete)},
                                (d2, which) -> {
                                    if (which == 0) edit(a, s, onConnect);
                                    else ServerStore.deleteUserServer(a, s.id);
                                })
                        .show();
                return true;
            });
        });
        dialog.show();
    }

    static void edit(Activity a, ServerEntry existing, Consumer<ServerEntry> onConnect) {
        View v = LayoutInflater.from(a).inflate(R.layout.dialog_server, null);
        EditText name = v.findViewById(R.id.serverName);
        EditText host = v.findViewById(R.id.serverHost);
        EditText port = v.findViewById(R.id.serverPort);
        EditText user = v.findViewById(R.id.serverUsername);
        EditText pass = v.findViewById(R.id.serverPassword);
        if (existing != null) {
            name.setText(existing.name);
            host.setText(existing.host);
            port.setText(String.valueOf(existing.port));
            user.setText(existing.username);
            pass.setText(existing.password);
        }
        AlertDialog d = new MaterialAlertDialogBuilder(a)
                .setTitle(existing == null ? R.string.serverAdd : R.string.serverEdit)
                .setView(v)
                .setPositiveButton(R.string.serverSaveConnect, null)
                .setNegativeButton(android.R.string.cancel, null)
                .create();
        d.setOnShowListener(x -> d.getButton(AlertDialog.BUTTON_POSITIVE).setOnClickListener(btn -> {
            String h = host.getText().toString().trim();
            if (TextUtils.isEmpty(h)) {
                host.setError(a.getString(R.string.serverHostRequired));
                return;
            }
            int p = ServerEntry.DEFAULT_PORT;
            try {
                String ps = port.getText().toString().trim();
                if (!ps.isEmpty()) p = Integer.parseInt(ps);
            } catch (NumberFormatException e) {
                port.setError(a.getString(R.string.serverPortInvalid));
                return;
            }
            if (p <= 0 || p > 65535) {
                port.setError(a.getString(R.string.serverPortInvalid));
                return;
            }
            ServerEntry s = existing != null ? existing : new ServerEntry();
            s.name = name.getText().toString().trim();
            s.host = h;
            s.port = p;
            s.username = user.getText().toString().trim();
            s.password = pass.getText().toString();
            ServerStore.saveUserServer(a, s);
            d.dismiss();
            onConnect.accept(s);
        }));
        d.show();
    }
}
