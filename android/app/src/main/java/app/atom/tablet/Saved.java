package app.atom.tablet;

import android.content.Context;
import android.content.SharedPreferences;
import android.security.keystore.KeyGenParameterSpec;
import android.security.keystore.KeyProperties;
import android.util.Base64;

import java.nio.charset.StandardCharsets;
import java.security.GeneralSecurityException;
import java.security.KeyStore;

import javax.crypto.Cipher;
import javax.crypto.KeyGenerator;
import javax.crypto.SecretKey;
import javax.crypto.spec.GCMParameterSpec;

/** The pairing, kept on this tablet. Its key is locked by one that never leaves the tablet's secure hardware. */
final class Saved {
    private static final String NAME = "atom", HOW = "AES/GCM/NoPadding";
    private final SharedPreferences file;

    Saved(Context context) {
        file = context.getSharedPreferences("pairing", Context.MODE_PRIVATE);
    }

    String host() {
        return file.getString("host", "");
    }

    void host(String host) {
        file.edit().putString("host", host).apply();
    }

    void keep(String host, Link.Pair pair) throws GeneralSecurityException {
        Cipher lock = Cipher.getInstance(HOW);
        lock.init(Cipher.ENCRYPT_MODE, key(true));
        String locked = text(lock.getIV()) + ":" + text(lock.doFinal(pair.token.getBytes(StandardCharsets.UTF_8)));
        file.edit().putString("host", host).putString("print", pair.print).putString("locked", locked).commit();
    }

    /** The pairing, or null when there is none that can be opened. */
    Link.Pair pair() {
        String print = file.getString("print", ""), locked = file.getString("locked", "");
        if (print.isEmpty() || locked.isEmpty()) return null;
        try {
            String[] parts = locked.split(":");
            Cipher lock = Cipher.getInstance(HOW);
            lock.init(Cipher.DECRYPT_MODE, key(false), new GCMParameterSpec(128, Base64.decode(parts[0], Base64.NO_WRAP)));
            return new Link.Pair(print, new String(lock.doFinal(Base64.decode(parts[1], Base64.NO_WRAP)), StandardCharsets.UTF_8));
        } catch (GeneralSecurityException | RuntimeException e) {
            return null;
        }
    }

    /** True once, so that Android's question about notifications comes only one time. */
    boolean firstAsk() {
        boolean first = !file.getBoolean("asked", false);
        if (first) file.edit().putBoolean("asked", true).apply();
        return first;
    }

    void forget() {
        file.edit().clear().commit();
    }

    private static String text(byte[] bytes) {
        return Base64.encodeToString(bytes, Base64.NO_WRAP);
    }

    private static SecretKey key(boolean make) throws GeneralSecurityException {
        KeyStore store = KeyStore.getInstance("AndroidKeyStore");
        try {
            store.load(null);
        } catch (java.io.IOException e) {
            throw new GeneralSecurityException(e);
        }
        SecretKey key = (SecretKey) store.getKey(NAME, null);
        if (key != null) return key;
        if (!make) throw new GeneralSecurityException("No key");
        KeyGenerator maker = KeyGenerator.getInstance(KeyProperties.KEY_ALGORITHM_AES, "AndroidKeyStore");
        maker.init(new KeyGenParameterSpec.Builder(NAME, KeyProperties.PURPOSE_ENCRYPT | KeyProperties.PURPOSE_DECRYPT)
                .setBlockModes(KeyProperties.BLOCK_MODE_GCM).setEncryptionPaddings(KeyProperties.ENCRYPTION_PADDING_NONE)
                .setKeySize(256).build());
        return maker.generateKey();
    }
}
