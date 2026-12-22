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
    private static final int CHUNK_MS = 100;
    static final int CHUNK_BYTES = SAMPLE_RATE * 2 * CHUNK_MS / 1000;
    private static final long TV_TIMEOUT_MS = 4000;
    private static final long MAX_LENGTH_MS = 15_000;
    private static final long MAX_SILENCE_MS = 4000;
    private static final long RESULT_MS = 3000;

    enum End { DONE, CANCELLED, MIC_FAILED, TV_DID_NOT_ANSWER }

    interface Listener {
        /** The TV is taking audio. */
        void onListening();
        /** Recording is over and the TV is working on it. */
        void onSent();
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
    private volatile boolean heardByTv;
    private long recorded;
    private int loudest;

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

    /** Stop listening. A search that was already spoken carries on. */
    void cancel() {
        if (!finishing) cancelled = true;
    }

    private void run() {
        End end;
        try {
            mic.start();
            remote.startVoice(this);
            end = stream();
        } catch (Exception e) {
            ConnectionLog.add("microphone failed: " + e);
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
        byte[] buffer = new byte[CHUNK_BYTES];
        boolean announced = false;
        while (true) {
            if (cancelled || !remote.isActive()) return End.CANCELLED;
            if (endedByTv) return End.DONE;
            long elapsed = millisSince(started);
            if (sessionId == null && elapsed > TV_TIMEOUT_MS) return End.TV_DID_NOT_ANSWER;
            if (sessionId != null && !announced) {
                announced = true;
                listener.onListening();
            }

            if (elapsed > MAX_LENGTH_MS || heardByTv) finishing = true;
            if (!finishing) {
                int n = mic.read(buffer);
                if (n < 0) return End.MIC_FAILED;
                pending.write(buffer, 0, n);
                measure(buffer, n);
            } else if (sessionId == null) {
                Thread.sleep(20); // released early: hold the audio until the TV answers
            }
            if (sessionId == null) continue;

            byte[] audio = pending.toByteArray();
            pending.reset();
            for (int at = 0; at < audio.length; at += CHUNK_BYTES) {
                remote.sendVoice(Arrays.copyOfRange(audio, at, Math.min(at + CHUNK_BYTES, audio.length)));
            }
            if (finishing) {
                mic.stop();
                ConnectionLog.add("app -> voice audio " + recorded / (2 * SAMPLE_RATE / 1000) + " ms, loudest "
                        + loudest * 100 / 32768 + "%");
                listener.onSent();
                return waitForTv();
            }
        }
    }

    /**
     * Ending the session straight after the last word makes the TV drop the search. Send silence,
     * so it notices the end of speech, and give it time to act before the session is closed.
     */
    private End waitForTv() throws InterruptedException {
        long started = System.nanoTime();
        byte[] silence = new byte[CHUNK_BYTES];
        while (!heardByTv && millisSince(started) < MAX_SILENCE_MS) {
            if (endedByTv || !remote.isActive()) return End.DONE;
            remote.sendVoice(silence);
            Thread.sleep(CHUNK_MS);
        }
        started = System.nanoTime();
        while (heardByTv && millisSince(started) < RESULT_MS) {
            if (endedByTv || !remote.isActive()) return End.DONE;
            Thread.sleep(CHUNK_MS);
        }
        return End.DONE;
    }

    private void measure(byte[] pcm, int length) {
        recorded += length;
        for (int i = 0; i + 1 < length; i += 2) {
            loudest = Math.max(loudest, Math.abs((pcm[i] & 0xff) | pcm[i + 1] << 8));
        }
    }

    private static long millisSince(long nanos) {
        return (System.nanoTime() - nanos) / 1_000_000;
    }

    // Called by RemoteClient from its reader thread.

    void onTvReady(int id) {
        sessionId = id;
    }

    /** The TV heard the end of the sentence. */
    void onTvHeard() {
        heardByTv = true;
    }

    void onTvEnded() {
        endedByTv = true;
    }
}
