package app.atom.tablet;

import android.content.Context;
import android.net.nsd.NsdManager;
import android.net.nsd.NsdServiceInfo;
import android.os.Handler;
import android.os.Looper;

import java.net.Inet4Address;
import java.nio.charset.StandardCharsets;
import java.util.ArrayDeque;
import java.util.function.BiConsumer;

/** Looks for Atom on the Wi-Fi. What it finds is only a hint: the certificate decides whether it really is Atom. */
final class Finder {
    private final NsdManager wifi;
    private final Handler main = new Handler(Looper.getMainLooper());
    private final ArrayDeque<NsdServiceInfo> queue = new ArrayDeque<>();
    private NsdManager.DiscoveryListener search;
    private BiConsumer<String, String> found;
    private boolean resolving;

    Finder(Context context) {
        wifi = context.getSystemService(NsdManager.class);
    }

    /** Calls back with an address and the start of its certificate's fingerprint, on the main thread. */
    void start(BiConsumer<String, String> found) {
        stop();
        this.found = found;
        search = new NsdManager.DiscoveryListener() {
            @Override public void onServiceFound(NsdServiceInfo service) {
                main.post(() -> { if (search == this) { queue.add(service); next(); } });
            }
            @Override public void onServiceLost(NsdServiceInfo service) {}
            @Override public void onDiscoveryStarted(String type) {}
            @Override public void onDiscoveryStopped(String type) {}
            @Override public void onStartDiscoveryFailed(String type, int error) { main.post(() -> { if (search == this) search = null; }); }
            @Override public void onStopDiscoveryFailed(String type, int error) {}
        };
        wifi.discoverServices("_atom._tcp", NsdManager.PROTOCOL_DNS_SD, search);
    }

    void stop() {
        queue.clear();
        found = null;
        if (search == null) return;
        NsdManager.DiscoveryListener old = search;
        search = null;
        try {
            wifi.stopServiceDiscovery(old);
        } catch (IllegalArgumentException e) {
            // it had already stopped
        }
    }

    // Android looks up one at a time.
    @SuppressWarnings("deprecation")
    private void next() {
        if (resolving || queue.isEmpty()) return;
        resolving = true;
        wifi.resolveService(queue.poll(), new NsdManager.ResolveListener() {
            @Override public void onResolveFailed(NsdServiceInfo service, int error) { main.post(() -> done(null)); }
            @Override public void onServiceResolved(NsdServiceInfo service) { main.post(() -> done(service)); }
        });
    }

    private void done(NsdServiceInfo service) {
        resolving = false;
        if (service != null && found != null && service.getHost() instanceof Inet4Address) {
            byte[] id = service.getAttributes().get("id");
            found.accept(service.getHost().getHostAddress() + ":" + service.getPort(), id == null ? "" : new String(id, StandardCharsets.UTF_8));
        }
        next();
    }
}
