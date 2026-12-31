package app.atom.tablet;

import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertFalse;
import static org.junit.Assert.assertTrue;
import static org.robolectric.Shadows.shadowOf;

import android.net.http.SslCertificate;
import android.net.http.SslError;
import android.os.Looper;

import org.junit.Before;
import org.junit.Test;
import org.junit.runner.RunWith;
import org.robolectric.Robolectric;
import org.robolectric.RobolectricTestRunner;
import org.robolectric.annotation.Config;
import org.robolectric.shadows.ShadowWebView;

import java.io.InputStream;
import java.security.cert.CertificateFactory;
import java.security.cert.X509Certificate;

@RunWith(RobolectricTestRunner.class)
@Config(sdk = 36)
public class HomeTest {
    private static final String SETUP = "file:///android_asset/setup.html";
    private Home home;
    private ShadowWebView web;

    @Before
    public void open() {
        home = Robolectric.setupActivity(Home.class);
        web = shadowOf(home.web);
    }

    private static X509Certificate certificate(String name) throws Exception {
        try (InputStream in = HomeTest.class.getResourceAsStream("/" + name)) {
            return (X509Certificate) CertificateFactory.getInstance("X.509").generateCertificate(in);
        }
    }

    private boolean trusts(X509Certificate shown, String url) {
        return home.trusts(new SslError(SslError.SSL_UNTRUSTED, new SslCertificate(shown), url));
    }

    private void pairWith(X509Certificate mac) throws Exception {
        new Saved(home).host("192.168.1.20:8766");
        home.pair = new Link.Pair(Link.print(mac), "key");
    }

    @Test
    public void startsWithPairing() {
        assertEquals(SETUP, web.getLastLoadedUrl());
        assertFalse(home.web.getSettings().getAllowFileAccess());
        assertTrue(home.web.getSettings().getJavaScriptEnabled());
    }

    @Test
    public void acceptsOnlyTheCertificateFromPairing() throws Exception {
        X509Certificate mac = certificate("mac.pem"), other = certificate("other.pem");
        assertFalse(trusts(mac, "https://192.168.1.20:8766/")); // not paired yet
        pairWith(mac);
        assertTrue(trusts(mac, "https://192.168.1.20:8766/"));
        assertFalse(trusts(other, "https://192.168.1.20:8766/"));
        assertFalse(trusts(mac, "https://elsewhere.example/"));
    }

    @Test
    public void turningAndComingBackAreSafe() {
        android.webkit.WebView before = home.web;
        home.onPause();
        home.onResume();
        shadowOf(Looper.getMainLooper()).idle();
        assertEquals(before, home.web);
    }
}
