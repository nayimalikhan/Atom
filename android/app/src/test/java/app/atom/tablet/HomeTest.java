package app.atom.tablet;

import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertFalse;
import static org.junit.Assert.assertTrue;
import static org.robolectric.Shadows.shadowOf;

import android.app.AlarmManager;
import android.app.Notification;
import android.app.NotificationManager;
import android.net.http.SslCertificate;
import android.net.http.SslError;
import android.os.Looper;
import android.view.WindowManager;

import org.junit.Before;
import org.junit.Test;
import org.junit.runner.RunWith;
import org.robolectric.Robolectric;
import org.robolectric.RobolectricTestRunner;
import org.robolectric.annotation.Config;
import org.robolectric.shadows.ShadowAlarmManager;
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
        home.onStop();
        assertEquals("window.atomAway?.()", web.getLastEvaluatedJavascript()); // a call doesn't go on behind other apps
        home.onStart();
        home.onResume();
        shadowOf(Looper.getMainLooper()).idle();
        assertEquals(before, home.web);
    }

    private static String item(int id, long at, String text) {
        return "{\"id\":" + id + ",\"at\":" + at / 1000 + ",\"text\":\"" + text + "\"}";
    }

    @Test
    public void remindersRingOnTheTabletUntilTheyAreDone() throws Exception {
        pairWith(certificate("mac.pem"));
        ShadowAlarmManager clock = shadowOf(home.getSystemService(AlarmManager.class));
        NotificationManager notes = home.getSystemService(NotificationManager.class);
        long soon = System.currentTimeMillis() + 120_000;

        assertTrue(Reminders.plan(home, "[" + item(1, soon, "Drink water") + "," + item(2, soon + 60_000, "Call Sana") + "," + item(3, soon - 240_000, "Old") + "]"));
        assertEquals(2, clock.getScheduledAlarms().size());
        assertTrue(Reminders.plan(home, "[" + item(1, soon, "Drink more water") + "]")); // one changed, one done
        assertEquals(1, clock.getScheduledAlarms().size());

        clock.getNextScheduledAlarm().operation.send();
        shadowOf(Looper.getMainLooper()).idle();
        assertEquals(1, notes.getActiveNotifications().length);
        assertEquals("Drink more water", notes.getActiveNotifications()[0].getNotification().extras.getString(Notification.EXTRA_TEXT));

        assertFalse(Reminders.plan(home, "[]")); // ticked off on the Mac
        assertEquals(0, notes.getActiveNotifications().length);
        assertEquals(0, clock.getScheduledAlarms().size());
    }

    @Test
    public void theScreenStaysOnOnlyWhileAtomListens() {
        int on = WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON;
        home.awake(true);
        assertEquals(on, home.getWindow().getAttributes().flags & on);
        home.awake(false);
        assertEquals(0, home.getWindow().getAttributes().flags & on);
    }
}
