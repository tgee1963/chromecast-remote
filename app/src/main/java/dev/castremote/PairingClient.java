package dev.castremote;

import java.io.InputStream;
import java.io.OutputStream;
import java.math.BigInteger;
import java.net.InetSocketAddress;
import java.net.Socket;
import java.security.MessageDigest;
import java.security.interfaces.RSAPublicKey;

import javax.net.ssl.SSLSocket;

/**
 * Pairing with a Google TV over port 6467 (Android TV Remote protocol v2).
 * Call {@link #start()} to make the TV show a 6-character code, then {@link #finish(String)}.
 */
final class PairingClient implements AutoCloseable {
    static final int PORT = 6467;

    private static final int STATUS_OK = 200;
    private static final int ENCODING_HEX = 3;
    private static final int ROLE_INPUT = 1;

    private final String host;
    private final CertManager certs;
    private final String clientName;
    private SSLSocket socket;
    private InputStream in;
    private OutputStream out;

    PairingClient(String host, CertManager certs, String clientName) {
        this.host = host;
        this.certs = certs;
        this.clientName = clientName;
    }

    /** Connects and asks the TV to display a pairing code. */
    void start() throws Exception {
        Socket raw = new Socket();
        raw.connect(new InetSocketAddress(host, PORT), 5000);
        socket = (SSLSocket) certs.sslContext().getSocketFactory().createSocket(raw, host, PORT, true);
        socket.setSoTimeout(15000);
        socket.startHandshake();
        in = socket.getInputStream();
        out = socket.getOutputStream();

        send(new Proto.Writer().message(10, new Proto.Writer()
                .string(1, "atvremote")
                .string(2, clientName)));
        expect(11);

        Proto.Writer encoding = new Proto.Writer().varint(1, ENCODING_HEX).varint(2, 6);
        send(new Proto.Writer().message(20, new Proto.Writer()
                .message(1, encoding)
                .varint(3, ROLE_INPUT)));
        expect(20);

        send(new Proto.Writer().message(30, new Proto.Writer()
                .message(1, encoding)
                .varint(2, ROLE_INPUT)));
        expect(31);
        // The TV now shows the code. Wait as long as the user needs to type it.
        socket.setSoTimeout(0);
    }

    /** Sends the code shown on the TV. Throws if the code is wrong. */
    void finish(String code) throws Exception {
        code = code.trim().toUpperCase();
        if (!code.matches("[0-9A-F]{6}")) throw new IllegalArgumentException("The code is 6 characters, 0-9 and A-F");
        socket.setSoTimeout(15000);

        RSAPublicKey client = (RSAPublicKey) certs.certificate().getPublicKey();
        RSAPublicKey server = (RSAPublicKey) socket.getSession().getPeerCertificates()[0].getPublicKey();
        MessageDigest sha = MessageDigest.getInstance("SHA-256");
        sha.update(unsigned(client.getModulus()));
        sha.update(unsigned(client.getPublicExponent()));
        sha.update(unsigned(server.getModulus()));
        sha.update(unsigned(server.getPublicExponent()));
        sha.update(hex(code.substring(2)));
        byte[] secret = sha.digest();
        if ((secret[0] & 0xff) != Integer.parseInt(code.substring(0, 2), 16)) {
            throw new IllegalArgumentException("That code doesn't match the one on the TV");
        }
        send(new Proto.Writer().message(40, new Proto.Writer().bytes(1, secret)));
        expect(41);
    }

    private void send(Proto.Writer body) throws Exception {
        byte[] msg = new Proto.Writer()
                .varint(1, 2)          // protocol_version
                .varint(2, STATUS_OK)  // status
                .toByteArray();
        byte[] b = body.toByteArray();
        byte[] all = new byte[msg.length + b.length];
        System.arraycopy(msg, 0, all, 0, msg.length);
        System.arraycopy(b, 0, all, msg.length, b.length);
        Proto.writeDelimited(out, all);
    }

    private Proto.Message expect(int field) throws Exception {
        Proto.Message m = Proto.parse(Proto.readDelimited(in));
        long status = m.getLong(2, 0);
        if (status != STATUS_OK) {
            throw new IllegalStateException(status == 402 ? "The TV rejected the code" : "The TV refused pairing (status " + status + ")");
        }
        if (!m.has(field)) throw new IllegalStateException("Unexpected reply from the TV");
        return m;
    }

    /** Big-endian magnitude without a sign byte, as the TV computes it. */
    static byte[] unsigned(BigInteger v) {
        byte[] b = v.toByteArray();
        if (b.length > 1 && b[0] == 0) {
            byte[] t = new byte[b.length - 1];
            System.arraycopy(b, 1, t, 0, t.length);
            return t;
        }
        return b;
    }

    private static byte[] hex(String s) {
        byte[] r = new byte[s.length() / 2];
        for (int i = 0; i < r.length; i++) r[i] = (byte) Integer.parseInt(s.substring(2 * i, 2 * i + 2), 16);
        return r;
    }

    @Override
    public void close() {
        try { if (socket != null) socket.close(); } catch (Exception ignored) {}
    }
}
