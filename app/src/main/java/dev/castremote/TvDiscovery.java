package dev.castremote;

import android.content.Context;
import android.net.nsd.NsdManager;
import android.net.nsd.NsdServiceInfo;
import android.os.Handler;
import android.os.Looper;

import java.util.ArrayDeque;
import java.util.Queue;

/** Finds Google TV devices on the Wi-Fi network over mDNS. */
final class TvDiscovery {
    static final String SERVICE_TYPE = "_androidtvremote2._tcp.";

    interface Listener {
        void onFound(String name, String host);
    }

    private final NsdManager nsd;
    private final Listener listener;
    private final Handler main = new Handler(Looper.getMainLooper());
    private final Queue<NsdServiceInfo> toResolve = new ArrayDeque<>();
    private boolean resolving;
    private NsdManager.DiscoveryListener discovery;

    TvDiscovery(Context c, Listener l) {
        nsd = (NsdManager) c.getSystemService(Context.NSD_SERVICE);
        listener = l;
    }

    void start() {
        stop();
        discovery = new NsdManager.DiscoveryListener() {
            public void onStartDiscoveryFailed(String t, int code) {}
            public void onStopDiscoveryFailed(String t, int code) {}
            public void onDiscoveryStarted(String t) {}
            public void onDiscoveryStopped(String t) {}
            public void onServiceLost(NsdServiceInfo s) {}
            public void onServiceFound(NsdServiceInfo s) {
                main.post(() -> {
                    toResolve.add(s);
                    resolveNext();
                });
            }
        };
        nsd.discoverServices(SERVICE_TYPE, NsdManager.PROTOCOL_DNS_SD, discovery);
    }

    @SuppressWarnings("deprecation")
    private void resolveNext() {
        if (resolving || toResolve.isEmpty()) return;
        resolving = true;
        nsd.resolveService(toResolve.poll(), new NsdManager.ResolveListener() {
            public void onResolveFailed(NsdServiceInfo s, int code) {
                main.post(() -> { resolving = false; resolveNext(); });
            }
            public void onServiceResolved(NsdServiceInfo s) {
                main.post(() -> {
                    resolving = false;
                    if (s.getHost() != null) listener.onFound(s.getServiceName(), s.getHost().getHostAddress());
                    resolveNext();
                });
            }
        });
    }

    void stop() {
        if (discovery != null) {
            try { nsd.stopServiceDiscovery(discovery); } catch (Exception ignored) {}
            discovery = null;
        }
        toResolve.clear();
    }
}
