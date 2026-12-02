/*
 * Radiomesh PTT — GPLv3 or later, see LICENSE.
 */

package me.radiomesh.ptt.util;

import android.content.Context;
import android.util.Log;

import java.io.ByteArrayOutputStream;
import java.io.File;
import java.io.FileInputStream;
import java.io.FileOutputStream;
import java.io.IOException;
import java.io.InputStream;

import se.lublin.humla.net.HumlaCertificateGenerator;

/**
 * Each install gets its own Mumble client certificate (PKCS#12, no password), generated on first
 * connect. It gives the device a stable identity, so a server admin can register it.
 */
public final class ClientCertificate {
    private static final String TAG = "ClientCertificate";
    private static final String FILE = "client-cert.p12";

    private ClientCertificate() {
    }

    public static synchronized byte[] get(Context context) {
        File f = new File(context.getFilesDir(), FILE);
        if (f.exists()) {
            try (InputStream in = new FileInputStream(f)) {
                ByteArrayOutputStream out = new ByteArrayOutputStream();
                byte[] buf = new byte[4096];
                int n;
                while ((n = in.read(buf)) > 0) out.write(buf, 0, n);
                return out.toByteArray();
            } catch (IOException e) {
                Log.w(TAG, "Could not read certificate", e);
            }
        }
        try {
            ByteArrayOutputStream out = new ByteArrayOutputStream();
            HumlaCertificateGenerator.generateCertificate(out);
            byte[] data = out.toByteArray();
            try (FileOutputStream fos = new FileOutputStream(f)) {
                fos.write(data);
            }
            Log.i(TAG, "Generated client certificate");
            return data;
        } catch (Exception e) {
            Log.e(TAG, "Could not generate certificate; connecting without one", e);
            return null;
        }
    }
}
