package dev.castremote;

import java.io.ByteArrayOutputStream;
import java.util.Arrays;

/**
 * One voice search: streams microphone audio to the TV, which does the listening and searching.
 *
 * The app sends the search key, the TV answers with a session id, and the audio follows under
 * that id. Recording starts right away, so words spoken before the TV answers aren't lost.
 */
final class VoiceSession {
    /** The TV expects 16-bit mono PCM at this rate. */
    static final int SAMPLE_RATE = 8000;
    /** Half a second of audio. Some TVs reject smaller chunks, and all drop us above 20 KB. */
    static final int CHUNK_BYTES = 8 * 1024;
    private static final long TV_TIMEOUT_MS = 4000;
    private static final long MAX_LENGTH_MS = 15_000;

    enum End { DONE, CANCELLED, MIC_FAILED, TV_DID_NOT_ANSWER }

    interface Listener {
        /** The TV is taking audio. */
        void onListening();
        void onEnded(End reason);
    }

    interface Microphone {
        void start() throws Exception;
        /** Blocks for the next audio; returns the byte count, or a negative number on failure. */
        int read(byte[] buffer);
        void stop();
    }

    private final RemoteClient remote;
    private final Microphone mic;
    private final Listener listener;
    private volatile Integer sessionId;
    private volatile boolean finishing;
    private volatile boolean cancelled;
    private volatile boolean endedByTv;

    VoiceSession(RemoteClient remote, Microphone mic, Listener listener) {
        this.remote = remote;
        this.mic = mic;
        this.listener = listener;
    }

    void start() {
        Thread t = new Thread(this::run, "voice");
        t.setDaemon(true);
        t.start();
    }

    /** The user is done talking: send what was recorded and let the TV act on it. */
    void finish() {
        finishing = true;
    }

    /** Stop without sending anything more. */
    void cancel() {
        cancelled = true;
    }

    private void run() {
        End end;
        try {
            mic.start();
            remote.startVoice(this);
            end = stream();
        } catch (Exception e) {
            end = End.MIC_FAILED;
        } finally {
            mic.stop();
            remote.endVoice(this, sessionId);
        }
        listener.onEnded(end);
    }

    private End stream() throws InterruptedException {
        long started = System.nanoTime();
        ByteArrayOutputStream pending = new ByteArrayOutputStream();
        byte[] buffer = new byte[1024];
        boolean announced = false;
        while (true) {
            if (cancelled || !remote.isActive()) return End.CANCELLED;
            if (endedByTv) return End.DONE;
            long elapsed = (System.nanoTime() - started) / 1_000_000;
            if (sessionId == null && elapsed > TV_TIMEOUT_MS) return End.TV_DID_NOT_ANSWER;
            if (sessionId != null && !announced) {
                announced = true;
                listener.onListening();
            }

            boolean lastWords = finishing || elapsed > MAX_LENGTH_MS;
            if (!lastWords) {
                int n = mic.read(buffer);
                if (n < 0) return End.MIC_FAILED;
                pending.write(buffer, 0, n);
            }
            if (sessionId == null) {
                if (lastWords) Thread.sleep(20); // released early: hold the audio until the TV answers
                continue;
            }
            byte[] audio = pending.toByteArray();
            int sent = 0;
            while (audio.length - sent >= CHUNK_BYTES) {
                remote.sendVoice(sessionId, Arrays.copyOfRange(audio, sent, sent + CHUNK_BYTES));
                sent += CHUNK_BYTES;
            }
            if (lastWords) {
                // copyOfRange pads the last chunk to full size with silence.
                if (sent < audio.length) {
                    remote.sendVoice(sessionId, Arrays.copyOfRange(audio, sent, sent + CHUNK_BYTES));
                }
                return End.DONE;
            }
            if (sent > 0) {
                pending.reset();
                pending.write(audio, sent, audio.length - sent);
            }
        }
    }

    // Called by RemoteClient from its reader thread.

    void onTvReady(int id) {
        sessionId = id;
    }

    void onTvEnded() {
        endedByTv = true;
    }
}
