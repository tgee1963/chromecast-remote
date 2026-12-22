package dev.castremote;

import android.os.Build;
import android.view.KeyEvent;

import java.io.InputStream;
import java.io.OutputStream;
import java.net.InetSocketAddress;
import java.net.Socket;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.RejectedExecutionException;

import javax.net.ssl.SSLSocket;

/** Control connection to a paired Google TV on port 6466. */
final class RemoteClient {
    static final int PORT = 6466;

    static final int DIRECTION_START_LONG = 1;
    static final int DIRECTION_END_LONG = 2;
    static final int DIRECTION_SHORT = 3;

    // Feature bits negotiated with the TV (same values Google's remote uses).
    static final int FEATURE_PING = 1;
    static final int FEATURE_KEY = 1 << 1;
    static final int FEATURE_VOICE = 1 << 3;
    static final int FEATURE_POWER = 1 << 5;
    static final int FEATURE_VOLUME = 1 << 6;
    static final int FEATURE_APP_LINK = 1 << 9;
    private static final int WANTED_FEATURES =
            FEATURE_PING | FEATURE_KEY | FEATURE_VOICE | FEATURE_POWER | FEATURE_VOLUME | FEATURE_APP_LINK;

    interface Listener {
        void onConnected();
        void onFeatures(int supportedByTv);
        void onDisconnected(Exception error, boolean needsPairing);
        void onVolume(int level, int max, boolean muted);
    }

    private final String host;
    private final CertManager certs;
    private final Listener listener;
    private final ExecutorService sender = Executors.newSingleThreadExecutor();
    private volatile SSLSocket socket;
    private volatile OutputStream out;
    private volatile boolean closed;
    private volatile VoiceSession voice;

    RemoteClient(String host, CertManager certs, Listener listener) {
        this.host = host;
        this.certs = certs;
        this.listener = listener;
    }

    void connect() {
        Thread t = new Thread(this::run, "remote-reader");
        t.setDaemon(true);
        t.start();
    }

    private void run() {
        boolean active = false;
        boolean reached = false;
        int features = WANTED_FEATURES;
        try {
            Socket raw = new Socket();
            raw.connect(new InetSocketAddress(host, PORT), 5000);
            reached = true;
            SSLSocket s = (SSLSocket) certs.sslContext().getSocketFactory().createSocket(raw, host, PORT, true);
            socket = s;
            s.startHandshake();
            out = s.getOutputStream();
            InputStream in = s.getInputStream();
            while (!closed) {
                Proto.Message m = Proto.parse(Proto.readDelimited(in));
                if (!m.has(8)) ConnectionLog.add("TV -> " + describe(m));
                if (m.has(1)) {
                    // remote_configure: the TV lists what it supports; answer with what we'll use.
                    int supported = (int) m.getMessage(1).getLong(1, WANTED_FEATURES);
                    features = WANTED_FEATURES & supported;
                    listener.onFeatures(supported);
                    send(new Proto.Writer().message(1, new Proto.Writer()
                            .varint(1, features)
                            .message(2, new Proto.Writer()
                                    .string(1, Build.MODEL)
                                    .string(2, Build.MANUFACTURER)
                                    .varint(3, 1)
                                    .string(4, "1")
                                    .string(5, "atvremote")
                                    .string(6, "1.0.0"))));
                } else if (m.has(2)) {
                    send(new Proto.Writer().message(2, new Proto.Writer().varint(1, features)));
                    if (!active) {
                        active = true;
                        ConnectionLog.add("connected to " + host);
                        listener.onConnected();
                    }
                } else if (m.has(8)) {
                    Proto.Message ping = m.getMessage(8);
                    send(new Proto.Writer().message(9, new Proto.Writer().varint(1, ping.getLong(1, 0))));
                } else if (m.has(30)) {
                    // remote_voice_begin: the TV opened a voice session after our search key.
                    VoiceSession v = voice;
                    if (v != null) {
                        int id = (int) m.getMessage(30).getLong(1, 0);
                        send(new Proto.Writer().message(30, new Proto.Writer().varint(1, id)));
                        v.onTvReady(id);
                    }
                } else if (m.has(31)) {
                    VoiceSession v = voice;
                    if (v != null) v.onTvHeard();
                } else if (m.has(32)) {
                    VoiceSession v = voice;
                    if (v != null) v.onTvEnded();
                } else if (m.has(50)) {
                    Proto.Message v = m.getMessage(50);
                    listener.onVolume((int) v.getLong(7, 0), (int) v.getLong(6, 0), v.getLong(8, 0) != 0);
                }
            }
        } catch (Exception e) {
            ConnectionLog.add("disconnected: " + e);
            if (!closed) {
                // The TV answered but dropped us before going active: it doesn't know our certificate.
                boolean needsPairing = reached && !active;
                listener.onDisconnected(e, needsPairing);
            }
        } finally {
            close();
        }
    }

    boolean isActive() {
        return out != null && !closed;
    }

    void sendKey(int keyCode, int direction) {
        ConnectionLog.add("app -> key " + keyCode + " " + (direction == DIRECTION_START_LONG ? "down"
                : direction == DIRECTION_END_LONG ? "up" : "press"));
        send(new Proto.Writer().message(10, new Proto.Writer().varint(1, keyCode).varint(2, direction)));
    }

    void launchApp(String link) {
        send(new Proto.Writer().message(90, new Proto.Writer().string(1, link)));
    }

    /** Ask the TV to listen. It answers with a session id, passed to the session. */
    void startVoice(VoiceSession session) {
        voice = session;
        sendKey(KeyEvent.KEYCODE_SEARCH, DIRECTION_SHORT);
    }

    /**
     * The TV reads everything in field 31 as audio, so the samples go in as they are. Older
     * public message definitions wrap them with a session id. That header can shift the 16-bit
     * samples by a byte and turn speech into noise (tronikos/androidtvremote2 PR 52).
     */
    void sendVoice(byte[] pcm) {
        send(new Proto.Writer().bytes(31, pcm));
    }

    /** sessionId is null if the TV never opened the session. */
    void endVoice(VoiceSession session, Integer sessionId) {
        if (voice == session) voice = null;
        ConnectionLog.add("app -> voice end session=" + sessionId);
        if (sessionId != null) send(new Proto.Writer().message(32, new Proto.Writer().varint(1, sessionId)));
    }

    private void send(Proto.Writer msg) {
        byte[] bytes = msg.toByteArray();
        if (sender.isShutdown()) return;
        Runnable write = () -> {
            OutputStream o = out;
            if (o == null) return;
            try {
                Proto.writeDelimited(o, bytes);
            } catch (Exception e) {
                if (!closed) {
                    close();
                    listener.onDisconnected(e, false);
                }
            }
        };
        try {
            sender.execute(write);
        } catch (RejectedExecutionException ignored) {
            // Closed by another thread since the check above.
        }
    }

    private static String describe(Proto.Message m) {
        if (m.has(1)) {
            Proto.Message c = m.getMessage(1);
            Proto.Message d = c.getMessage(2);
            return "configure features=0x" + Integer.toHexString((int) c.getLong(1, 0))
                    + (d == null ? "" : " " + d.getString(2) + " " + d.getString(1) + " v" + d.getString(6));
        }
        if (m.has(2)) return "set active";
        if (m.has(3)) return "error " + m.getMessage(3).fields;
        if (m.has(30)) return "voice begin session=" + m.getMessage(30).getLong(1, 0);
        if (m.has(31)) return "voice heard";
        if (m.has(32)) return "voice end session=" + m.getMessage(32).getLong(1, 0);
        if (m.has(40)) return "power " + (m.getMessage(40).getLong(1, 0) != 0 ? "on" : "off");
        if (m.has(50)) {
            Proto.Message v = m.getMessage(50);
            return "volume level=" + v.getLong(7, -1) + " max=" + v.getLong(6, -1)
                    + " muted=" + (v.getLong(8, 0) != 0) + " player=" + v.getString(3);
        }
        return "message fields " + m.fields.keySet();
    }

    void close() {
        closed = true;
        out = null;
        sender.shutdown();
        try { if (socket != null) socket.close(); } catch (Exception ignored) {}
    }
}
