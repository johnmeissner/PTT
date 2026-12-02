/*
 * Radiomesh PTT — GPLv3 or later, see LICENSE.
 */

package me.radiomesh.ptt.util;

import android.content.Context;

import java.io.File;
import java.io.FileInputStream;
import java.io.FileNotFoundException;
import java.io.FileOutputStream;
import java.security.KeyStore;
import java.security.MessageDigest;
import java.security.cert.X509Certificate;

/**
 * Server certificates the user chose to trust (self-signed servers). Publicly trusted
 * certificates (e.g. Let's Encrypt) never need this: Humla checks the system store first.
 */
public final class TrustStore {
    private static final String FILE = "trusted-servers.bks";
    public static final String PASSWORD = "";
    public static final String FORMAT = "BKS";

    private TrustStore() {
    }

    public static String path(Context c) {
        File f = new File(c.getFilesDir(), FILE);
        return f.exists() ? f.getAbsolutePath() : null;
    }

    public static synchronized void add(Context c, X509Certificate cert) throws Exception {
        KeyStore ks = KeyStore.getInstance(FORMAT);
        try (FileInputStream in = c.openFileInput(FILE)) {
            ks.load(in, PASSWORD.toCharArray());
        } catch (FileNotFoundException e) {
            ks.load(null, null);
        }
        ks.setCertificateEntry(fingerprint(cert), cert);
        try (FileOutputStream out = c.openFileOutput(FILE, Context.MODE_PRIVATE)) {
            ks.store(out, PASSWORD.toCharArray());
        }
    }

    public static void clear(Context c) {
        c.deleteFile(FILE);
    }

    public static String fingerprint(X509Certificate cert) {
        try {
            byte[] d = MessageDigest.getInstance("SHA-256").digest(cert.getEncoded());
            StringBuilder sb = new StringBuilder();
            for (int i = 0; i < d.length; i++) {
                if (i > 0) sb.append(':');
                sb.append(String.format("%02X", d[i] & 0xff));
            }
            return sb.toString();
        } catch (Exception e) {
            return String.valueOf(cert.hashCode());
        }
    }
}
