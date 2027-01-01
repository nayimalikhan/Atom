package app.atom.tablet;

import android.Manifest;
import android.app.Activity;
import android.content.ActivityNotFoundException;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.graphics.Insets;
import android.media.AudioManager;
import android.net.Uri;
import android.net.http.SslCertificate;
import android.net.http.SslError;
import android.os.Build;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.view.WindowInsets;
import android.view.WindowManager;
import android.view.WindowInsetsController;
import android.webkit.CookieManager;
import android.webkit.JavascriptInterface;
import android.webkit.PermissionRequest;
import android.webkit.SslErrorHandler;
import android.webkit.WebChromeClient;
import android.webkit.WebResourceError;
import android.webkit.WebResourceRequest;
import android.webkit.WebResourceResponse;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.FrameLayout;

import org.json.JSONObject;

import java.security.GeneralSecurityException;
import java.security.cert.CertificateException;
import java.security.cert.X509Certificate;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;

/**
 * One screen that shows Atom's own window from the Mac. All the work, memory and rules stay there.
 * The only other page is setup.html inside the app, for pairing and for when the Mac can't be reached.
 */
public final class Home extends Activity {
    private static final String SETUP = "file:///android_asset/setup.html";
    private final Handler main = new Handler(Looper.getMainLooper());
    private final ExecutorService work = Executors.newSingleThreadExecutor();
    WebView web;                      // these two are open to tests
    private Saved saved;
    private Finder finder;
    private Voice voice;
    Link.Pair pair;                   // null until this tablet is paired
    private String screen = "pair";   // what setup.html shows: pair, lost or removed
    private volatile boolean setup;   // true only while the app's own page is on screen
    private PermissionRequest asking;

    @Override
    protected void onCreate(Bundle state) {
        super.onCreate(state);
        saved = new Saved(this);
        finder = new Finder(this);
        voice = new Voice(this, (id, what) -> main.post(() -> run("window.atomSpoke?.(" + JSONObject.quote(id) + "," + JSONObject.quote(what) + ")")));
        pair = saved.pair();
        setVolumeControlStream(AudioManager.STREAM_MUSIC);

        web = new WebView(this);
        web.setBackgroundColor(getColor(R.color.back));
        WebSettings settings = web.getSettings();
        settings.setJavaScriptEnabled(true);
        settings.setDomStorageEnabled(true);
        settings.setAllowFileAccess(false); // the app's own assets still work
        settings.setAllowContentAccess(false);
        settings.setMixedContentMode(WebSettings.MIXED_CONTENT_NEVER_ALLOW);
        settings.setMediaPlaybackRequiresUserGesture(false);
        CookieManager.getInstance().setAcceptThirdPartyCookies(web, false);
        web.addJavascriptInterface(new Speaker(), "AtomTablet");
        web.addJavascriptInterface(new Setup(), "AtomSetup");
        web.setWebViewClient(new Pages());
        web.setWebChromeClient(new Asks());

        FrameLayout frame = new FrameLayout(this);
        frame.addView(web);
        if (Build.VERSION.SDK_INT >= 30) {
            getWindow().setDecorFitsSystemWindows(false);
            int dark = WindowInsetsController.APPEARANCE_LIGHT_STATUS_BARS | WindowInsetsController.APPEARANCE_LIGHT_NAVIGATION_BARS;
            getWindow().getDecorView().getWindowInsetsController().setSystemBarsAppearance(getResources().getBoolean(R.bool.light) ? dark : 0, dark);
            frame.setOnApplyWindowInsetsListener((view, insets) -> {
                Insets edges = insets.getInsets(WindowInsets.Type.systemBars() | WindowInsets.Type.displayCutout() | WindowInsets.Type.ime());
                view.setPadding(edges.left, edges.top, edges.right, edges.bottom);
                return WindowInsets.CONSUMED;
            });
        }
        setContentView(frame);
        if (pair == null) show("pair");
        else open();
    }

    @Override
    protected void onResume() {
        super.onResume();
        if (setup) run("window.again?.()");
    }

    @Override
    protected void onPause() {
        finder.stop();
        super.onPause();
    }

    @Override
    protected void onStart() {
        super.onStart();
        web.onResume();
    }

    /** Left for another app. A question from Android, such as the one about the microphone, only pauses. */
    @Override
    protected void onStop() {
        run("window.atomAway?.()");
        voice.hush();
        web.onPause();
        super.onStop();
    }

    void awake(boolean on) {
        if (on) getWindow().addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
        else getWindow().clearFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
    }

    /** Once there is something to remind of, and only once, ask whether Atom may show it. */
    void remind(String list) {
        if (setup || pair == null || isDestroyed()) return;
        boolean any = Reminders.plan(this, list);
        if (any && Build.VERSION.SDK_INT >= 33 && saved.firstAsk()
                && checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED) {
            requestPermissions(new String[] {Manifest.permission.POST_NOTIFICATIONS}, 2);
        }
    }

    @Override
    protected void onDestroy() {
        finder.stop();
        voice.close();
        work.shutdown();
        main.removeCallbacksAndMessages(null);
        web.destroy();
        super.onDestroy();
    }

    private void run(String script) {
        if (!isDestroyed()) web.evaluateJavascript(script, null);
    }

    private String home() {
        return "https://" + saved.host();
    }

    /** Show Atom. The key is a cookie that only this address gets, and only after the certificate matches. */
    private void open() {
        setup = false;
        awake(false);
        finder.stop();
        CookieManager cookies = CookieManager.getInstance();
        cookies.removeAllCookies(gone -> {
            if (isDestroyed() || pair == null) return;
            cookies.setCookie(home(), "atom=" + pair.token + "; Path=/; Secure; HttpOnly; SameSite=Strict",
                    set -> { if (!isDestroyed()) web.loadUrl(home() + "/"); });
        });
    }

    private void show(String what) {
        screen = what;
        setup = true;
        awake(false);
        if (!what.equals("lost")) Reminders.plan(this, "[]");
        web.loadUrl(SETUP);
    }

    boolean trusts(SslError error) {
        SslCertificate given = error.getCertificate();
        X509Certificate certificate = given == null ? null : given.getX509Certificate();
        try {
            return pair != null && certificate != null && error.getUrl().startsWith(home() + "/")
                    && Link.same(pair.print, Link.print(certificate));
        } catch (CertificateException e) {
            return false;
        }
    }

    private final class Pages extends WebViewClient {
        @Override
        public boolean shouldOverrideUrlLoading(WebView view, WebResourceRequest request) {
            Uri to = request.getUrl();
            if (to.toString().startsWith(home() + "/")) return false;
            if ("https".equals(to.getScheme()) && request.hasGesture()) {
                try {
                    startActivity(new Intent(Intent.ACTION_VIEW, to).addCategory(Intent.CATEGORY_BROWSABLE));
                } catch (ActivityNotFoundException e) {
                    // no browser
                }
            }
            return true;
        }

        /** Atom's certificate is its own, so Android always asks. Only the exact one from pairing gets a yes. */
        @Override
        public void onReceivedSslError(WebView view, SslErrorHandler handler, SslError error) {
            if (trusts(error)) {
                handler.proceed();
                return;
            }
            handler.cancel();
            show("lost");
        }

        @Override
        public void onReceivedError(WebView view, WebResourceRequest request, WebResourceError error) {
            if (request.isForMainFrame() && !setup) show("lost");
        }

        @Override
        public void onReceivedHttpError(WebView view, WebResourceRequest request, WebResourceResponse answer) {
            if (request.isForMainFrame() && !setup) show(answer.getStatusCode() == 403 ? "removed" : "lost");
        }

        @Override
        public boolean onRenderProcessGone(WebView view, android.webkit.RenderProcessGoneDetail detail) {
            recreate();
            return true;
        }
    }

    /** The microphone, only for Atom's own page. */
    private final class Asks extends WebChromeClient {
        @Override
        public void onPermissionRequest(PermissionRequest request) {
            boolean sound = request.getResources().length == 1 && PermissionRequest.RESOURCE_AUDIO_CAPTURE.equals(request.getResources()[0]);
            if (!sound || setup || !Uri.parse(home()).getAuthority().equals(request.getOrigin().getAuthority())) {
                request.deny();
            } else if (checkSelfPermission(Manifest.permission.RECORD_AUDIO) == PackageManager.PERMISSION_GRANTED) {
                request.grant(request.getResources());
            } else {
                asking = request;
                requestPermissions(new String[] {Manifest.permission.RECORD_AUDIO}, 1);
            }
        }
    }

    @Override
    public void onRequestPermissionsResult(int code, String[] names, int[] answers) {
        if (code != 1 || asking == null) return;
        if (answers.length > 0 && answers[0] == PackageManager.PERMISSION_GRANTED) asking.grant(asking.getResources());
        else asking.deny();
        asking = null;
    }

    /** What Atom's page may ask of the tablet: to read words out, to stop, and to look for the Mac again. */
    private final class Speaker {
        @JavascriptInterface
        public void say(String id, String words) {
            voice.say(id, words.length() > 3000 ? words.substring(0, 3000) : words);
        }

        @JavascriptInterface
        public void pace(double wanted) {
            voice.pace(wanted);
        }

        @JavascriptInterface
        public void hush() {
            voice.hush();
        }

        /** Keep the screen on, during a call or a recording. */
        @JavascriptInterface
        public void awake(boolean on) {
            main.post(() -> { if (!isDestroyed()) Home.this.awake(on && !setup); });
        }

        @JavascriptInterface
        public void reminders(String list) {
            main.post(() -> remind(list));
        }

        /** The Mac has stopped answering. */
        @JavascriptInterface
        public void lost() {
            main.post(() -> { if (!setup && pair != null && !isDestroyed()) show("lost"); });
        }
    }

    /** What setup.html may ask. Atom's page gets no answer here. */
    private final class Setup {
        @JavascriptInterface
        public String screen() {
            return setup ? screen : "";
        }

        /** Look for Atom. For a tablet that is already paired, only its own Mac counts. */
        @JavascriptInterface
        public void find() {
            if (!setup) return;
            main.post(() -> finder.start((host, id) -> {
                if (!setup) return;
                if (pair == null) {
                    run("window.found?.(" + JSONObject.quote(host) + ")");
                } else if (screen.equals("lost") && !id.isEmpty() && pair.print.startsWith(id)) {
                    saved.host(host);
                    open();
                }
            }));
        }

        @JavascriptInterface
        public void retry() {
            if (setup) main.post(() -> { if (pair != null) open(); });
        }

        @JavascriptInterface
        public void forget() {
            if (!setup) return;
            main.post(() -> {
                saved.forget();
                pair = null;
                show("pair");
            });
        }

        @JavascriptInterface
        public void pair(String typed, String code) {
            if (!setup) return;
            String host = typed.trim().contains(":") ? typed.trim() : typed.trim() + ":" + Link.PORT;
            work.execute(() -> {
                String problem;
                try {
                    if (!host.matches("[A-Za-z0-9.-]+:\\d{1,5}")) throw new Link.Problem("That address doesn’t look right. It’s on your Mac, under the code.");
                    Link.Pair made = Link.pair(host, code, Build.MODEL);
                    saved.keep(host, made);
                    main.post(() -> {
                        if (isDestroyed()) return;
                        pair = made;
                        open();
                    });
                    return;
                } catch (Link.Problem e) {
                    problem = e.getMessage();
                } catch (GeneralSecurityException e) {
                    problem = "This tablet couldn’t store the pairing safely.";
                }
                String words = problem;
                main.post(() -> run("window.failed?.(" + JSONObject.quote(words) + ")"));
            });
        }
    }
}
