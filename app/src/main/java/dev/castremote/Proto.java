package dev.castremote;

import java.io.ByteArrayOutputStream;
import java.io.EOFException;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.HashMap;
import java.util.List;
import java.util.Map;

/** Minimal protobuf encoder/decoder, enough for the Android TV Remote v2 protocol. */
final class Proto {
    private Proto() {}

    static final class Writer {
        private final ByteArrayOutputStream out = new ByteArrayOutputStream();

        Writer varint(int field, long value) {
            writeRawVarint(out, ((long) field << 3));
            writeRawVarint(out, value);
            return this;
        }

        Writer bytes(int field, byte[] value) {
            writeRawVarint(out, ((long) field << 3) | 2);
            writeRawVarint(out, value.length);
            out.write(value, 0, value.length);
            return this;
        }

        Writer string(int field, String value) {
            return bytes(field, value.getBytes(StandardCharsets.UTF_8));
        }

        Writer message(int field, Writer value) {
            return bytes(field, value.toByteArray());
        }

        byte[] toByteArray() {
            return out.toByteArray();
        }
    }

    /** Decoded message: field number -> values (Long for varints, byte[] for length-delimited). */
    static final class Message {
        final Map<Integer, List<Object>> fields = new HashMap<>();

        boolean has(int field) {
            return fields.containsKey(field);
        }

        long getLong(int field, long def) {
            List<Object> v = fields.get(field);
            if (v == null || !(v.get(0) instanceof Long)) return def;
            return (Long) v.get(0);
        }

        byte[] getBytes(int field) {
            List<Object> v = fields.get(field);
            if (v == null || !(v.get(0) instanceof byte[])) return null;
            return (byte[]) v.get(0);
        }

        String getString(int field) {
            byte[] b = getBytes(field);
            return b == null ? null : new String(b, StandardCharsets.UTF_8);
        }

        Message getMessage(int field) {
            byte[] b = getBytes(field);
            return b == null ? null : parse(b);
        }
    }

    static Message parse(byte[] data) {
        Message m = new Message();
        int[] pos = {0};
        while (pos[0] < data.length) {
            long key = readRawVarint(data, pos);
            int field = (int) (key >>> 3);
            int type = (int) (key & 7);
            Object value;
            switch (type) {
                case 0:
                    value = readRawVarint(data, pos);
                    break;
                case 1:
                    pos[0] += 8;
                    continue;
                case 2: {
                    int len = (int) readRawVarint(data, pos);
                    byte[] b = new byte[len];
                    System.arraycopy(data, pos[0], b, 0, len);
                    pos[0] += len;
                    value = b;
                    break;
                }
                case 5:
                    pos[0] += 4;
                    continue;
                default:
                    throw new IllegalArgumentException("Unsupported wire type " + type);
            }
            m.fields.computeIfAbsent(field, k -> new ArrayList<>()).add(value);
        }
        return m;
    }

    /** Writes a varint length prefix followed by the message. */
    static void writeDelimited(OutputStream os, byte[] msg) throws IOException {
        ByteArrayOutputStream b = new ByteArrayOutputStream();
        writeRawVarint(b, msg.length);
        b.write(msg, 0, msg.length);
        os.write(b.toByteArray());
        os.flush();
    }

    static byte[] readDelimited(InputStream is) throws IOException {
        long len = 0;
        int shift = 0;
        while (true) {
            int c = is.read();
            if (c < 0) throw new EOFException("Connection closed");
            len |= (long) (c & 0x7f) << shift;
            if ((c & 0x80) == 0) break;
            shift += 7;
            if (shift > 35) throw new IOException("Bad length prefix");
        }
        if (len > 1 << 20) throw new IOException("Message too large");
        byte[] buf = new byte[(int) len];
        int off = 0;
        while (off < buf.length) {
            int n = is.read(buf, off, buf.length - off);
            if (n < 0) throw new EOFException("Connection closed");
            off += n;
        }
        return buf;
    }

    private static void writeRawVarint(ByteArrayOutputStream out, long v) {
        while ((v & ~0x7fL) != 0) {
            out.write((int) ((v & 0x7f) | 0x80));
            v >>>= 7;
        }
        out.write((int) v);
    }

    private static long readRawVarint(byte[] data, int[] pos) {
        long result = 0;
        int shift = 0;
        while (true) {
            int b = data[pos[0]++] & 0xff;
            result |= (long) (b & 0x7f) << shift;
            if ((b & 0x80) == 0) return result;
            shift += 7;
        }
    }
}
