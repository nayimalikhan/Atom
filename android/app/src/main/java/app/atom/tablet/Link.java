package app.atom.tablet;

import org.json.JSONException;
import org.json.JSONObject;

import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.URL;
import java.nio.charset.StandardCharsets;
import java.security.GeneralSecurityException;
import java.security.MessageDigest;
import java.security.SecureRandom;
import java.security.cert.CertificateException;
import java.security.cert.X509Certificate;

import javax.crypto.Mac;
import javax.crypto.SecretKeyFactory;
import javax.crypto.spec.PBEKeySpec;
import javax.crypto.spec.SecretKeySpec;
import javax.net.ssl.HttpsURLConnection;
import javax.net.ssl.SSLContext;
import javax.net.ssl.TrustManager;
import javax.net.ssl.X509TrustManager;

/**
 * Pairing with Atom on the Mac. It matches atom/tablet.py, and uses nothing from Android so that it can be tested alone.
 *
 * The code itself is never sent. Each side proves that it knows it, together with the certificate this tablet sees, so
 * someone in between who shows another certificate fails. The certificate is trusted only after the Mac's own proof.
 */
final class Link {
    static final int PORT = 8766;
    private static final int ROUNDS = 600_000;

    /** What the tablet keeps: the Mac's certificate, and this tablet's own key. */
    static final class Pair {
        final String print, token;

        Pair(String print, String token) {
            this.print = print;
            this.token = token;
        }
    }

    /** Something to tell the owner, in plain words. */
    static final class Problem extends Exception {
        Problem(String words) {
            super(words);
        }
    }

    /** Notes the first certificate it sees, then accepts no other for the rest of this pairing. */
    private static final class OneCertificate implements X509TrustManager {
        String print;

        @Override
        public synchronized void checkServerTrusted(X509Certificate[] chain, String type) throws CertificateException {
            String seen = print(chain[0]);
            if (print == null) print = seen;
            else if (!print.equals(seen)) throw new CertificateException("The certificate changed");
        }

        @Override
        public void checkClientTrusted(X509Certificate[] chain, String type) throws CertificateException {
            throw new CertificateException();
        }

        @Override
        public X509Certificate[] getAcceptedIssuers() {
            return new X509Certificate[0];
        }
    }

    static Pair pair(String host, String typed, String name) throws Problem {
        String code = typed.toUpperCase(java.util.Locale.ROOT).replaceAll("[^A-Z0-9]", "");
        if (code.length() != 8) throw new Problem("The code has eight letters and numbers.");
        try {
            OneCertificate trust = new OneCertificate();
            SSLContext tls = SSLContext.getInstance("TLS");
            tls.init(null, new TrustManager[] {trust}, null);

            String salt = post(tls, host, "/pair/start", new JSONObject()).getString("salt");
            String print = trust.print, nonce = hex(random(16));
            byte[] key = SecretKeyFactory.getInstance("PBKDF2WithHmacSHA256")
                    .generateSecret(new PBEKeySpec(code.toCharArray(), salt.getBytes(StandardCharsets.UTF_8), ROUNDS, 256)).getEncoded();
            JSONObject answer = post(tls, host, "/pair/finish", new JSONObject()
                    .put("nonce", nonce).put("name", name).put("proof", proof(key, "tablet", nonce, print)));
            String token = answer.getString("token");
            if (!same(proof(key, "mac", nonce, print, token), answer.getString("proof"))) {
                throw new Problem("That wasn’t your Mac answering, so nothing was paired.");
            }
            return new Pair(print, token);
        } catch (JSONException e) {
            throw new Problem("Something answered, but it wasn’t Atom.");
        } catch (IOException e) {
            throw new Problem("I couldn’t reach Atom there. Is your Mac awake and on this Wi-Fi?");
        } catch (GeneralSecurityException e) {
            throw new Problem("This tablet couldn’t set up a secure link.");
        }
    }

    private static JSONObject post(SSLContext tls, String host, String path, JSONObject body) throws IOException, JSONException, Problem {
        HttpsURLConnection line = (HttpsURLConnection) new URL("https://" + host + path).openConnection();
        line.setSSLSocketFactory(tls.getSocketFactory());
        line.setHostnameVerifier((name, session) -> true); // the proofs show who it is, not the address
        line.setConnectTimeout(6000);
        line.setReadTimeout(15000);
        line.setInstanceFollowRedirects(false);
        line.setDoOutput(true);
        line.setRequestProperty("Content-Type", "application/json");
        try {
            try (OutputStream out = line.getOutputStream()) {
                out.write(body.toString().getBytes(StandardCharsets.UTF_8));
            }
            int status = line.getResponseCode();
            try (InputStream in = status < 400 ? line.getInputStream() : line.getErrorStream()) {
                JSONObject answer = new JSONObject(read(in));
                if (status != 200) throw new Problem(answer.getString("error"));
                return answer;
            }
        } finally {
            line.disconnect();
        }
    }

    private static String read(InputStream in) throws IOException {
        if (in == null) return "";
        ByteArrayOutputStream all = new ByteArrayOutputStream();
        byte[] piece = new byte[4096];
        for (int n; (n = in.read(piece)) > 0 && all.size() < 20_000; ) all.write(piece, 0, n);
        return new String(all.toByteArray(), StandardCharsets.UTF_8);
    }

    static String print(X509Certificate certificate) throws CertificateException {
        try {
            return hex(MessageDigest.getInstance("SHA-256").digest(certificate.getEncoded()));
        } catch (GeneralSecurityException e) {
            throw new CertificateException(e);
        }
    }

    static boolean same(String one, String two) {
        return MessageDigest.isEqual(one.getBytes(StandardCharsets.UTF_8), two.getBytes(StandardCharsets.UTF_8));
    }

    private static String proof(byte[] key, String... parts) throws GeneralSecurityException {
        Mac mac = Mac.getInstance("HmacSHA256");
        mac.init(new SecretKeySpec(key, "HmacSHA256"));
        return hex(mac.doFinal(String.join("\n", parts).getBytes(StandardCharsets.UTF_8)));
    }

    private static byte[] random(int size) {
        byte[] bytes = new byte[size];
        new SecureRandom().nextBytes(bytes);
        return bytes;
    }

    private static String hex(byte[] bytes) {
        StringBuilder text = new StringBuilder();
        for (byte b : bytes) text.append(String.format("%02x", b));
        return text.toString();
    }

    private Link() {}
}
