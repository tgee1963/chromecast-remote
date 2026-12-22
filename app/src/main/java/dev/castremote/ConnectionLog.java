package dev.castremote;

import java.text.SimpleDateFormat;
import java.util.ArrayDeque;
import java.util.Date;
import java.util.Locale;

/** Small in-memory log of what the app and the TV said to each other, for troubleshooting. */
final class ConnectionLog {
    private static final int MAX = 200;
    private static final ArrayDeque<String> lines = new ArrayDeque<>();
    private static final SimpleDateFormat time = new SimpleDateFormat("HH:mm:ss.SSS", Locale.US);

    private ConnectionLog() {}

    static synchronized void add(String line) {
        if (lines.size() >= MAX) lines.removeFirst();
        lines.addLast(time.format(new Date()) + "  " + line);
    }

    static synchronized String dump() {
        if (lines.isEmpty()) return "(nothing yet)";
        StringBuilder b = new StringBuilder();
        for (String l : lines) b.append(l).append('\n');
        return b.toString();
    }

    static synchronized void clear() {
        lines.clear();
    }
}
