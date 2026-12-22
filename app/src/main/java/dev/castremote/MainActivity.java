package dev.castremote;

import android.Manifest;
import android.app.Activity;
import android.app.AlertDialog;
import android.content.Intent;
import android.content.SharedPreferences;
import android.content.pm.PackageManager;
import android.graphics.Color;
import android.graphics.Insets;
import android.graphics.drawable.GradientDrawable;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.text.InputFilter;
import android.text.InputType;
import android.util.TypedValue;
import android.view.Gravity;
import android.view.HapticFeedbackConstants;
import android.view.KeyEvent;
import android.view.MotionEvent;
import android.view.View;
import android.view.ViewGroup;
import android.view.WindowInsets;
import android.widget.ArrayAdapter;
import android.widget.EditText;
import android.widget.FrameLayout;
import android.widget.ImageView;
import android.widget.LinearLayout;
import android.widget.PopupMenu;
import android.widget.ScrollView;
import android.widget.TextView;
import android.widget.Toast;

import java.util.ArrayList;
import java.util.List;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;

public class MainActivity extends Activity implements RemoteClient.Listener {
    private static final int BG = 0xFF101317;
    private static final int BUTTON = 0xFF2B2F36;
    private static final int TEXT = 0xFFE6E9EE;
    private static final int DIM = 0xFF8A93A0;
    private static final int LISTENING = 0xFFD93025;
    private static final String VOICE_HINT = "Hold the mic and speak, or tap it";

    private final Handler main = new Handler(Looper.getMainLooper());
    private final ExecutorService io = Executors.newCachedThreadPool();
    private SharedPreferences prefs;
    private CertManager certs;
    private RemoteClient remote;
    private TextView deviceLabel;
    private View statusDot;
    private TextView volumeLabel;
    private boolean pairingInProgress;
    private boolean resumed;
    private boolean tvSupportsVolume = true;
    private boolean tvSupportsVoice = true;
    private View micButton;
    private TextView voiceLabel;
    private VoiceSession voice;

    // key repeat while a button is held
    private int heldKey;
    private final Runnable repeat = new Runnable() {
        @Override public void run() {
            if (heldKey == 0) return;
            sendKey(heldKey);
            main.postDelayed(this, 110);
        }
    };

    @Override
    protected void onCreate(Bundle b) {
        super.onCreate(b);
        prefs = getSharedPreferences("remote", MODE_PRIVATE);
        certs = new CertManager(getFilesDir());
        getWindow().setStatusBarColor(BG);
        getWindow().setNavigationBarColor(BG);
        setContentView(buildUi());
        io.execute(() -> {
            try { certs.load(); } catch (Exception e) { toast("Couldn't create the remote's key: " + e.getMessage()); }
        });
        long lastCheck = prefs.getLong("lastUpdateCheck", 0);
        if (System.currentTimeMillis() - lastCheck > 12 * 3600_000L) checkForUpdates(false);
    }

    @Override
    protected void onResume() {
        super.onResume();
        resumed = true;
        String host = prefs.getString("host", null);
        if (host == null) {
            if (!pairingInProgress) showDevicePicker();
        } else if (remote == null || !remote.isActive()) {
            connect(host);
        }
    }

    @Override
    protected void onPause() {
        super.onPause();
        resumed = false;
        if (downKey != 0) keyUp(downKey);
        releaseKey();
        if (voice != null) voice.cancel();
    }

    @Override
    protected void onDestroy() {
        super.onDestroy();
        if (remote != null) remote.close();
        io.shutdownNow();
    }

    // ---------------- UI ----------------

    private int dp(float v) {
        return Math.round(TypedValue.applyDimension(TypedValue.COMPLEX_UNIT_DIP, v, getResources().getDisplayMetrics()));
    }

    private View buildUi() {
        LinearLayout root = new LinearLayout(this);
        root.setOrientation(LinearLayout.VERTICAL);
        root.setBackgroundColor(BG);
        root.setGravity(Gravity.CENTER_HORIZONTAL);
        int pad = dp(20);
        root.setOnApplyWindowInsetsListener((v, insets) -> {
            int top, bottom;
            if (Build.VERSION.SDK_INT >= 30) {
                Insets i = insets.getInsets(WindowInsets.Type.systemBars() | WindowInsets.Type.displayCutout());
                top = i.top;
                bottom = i.bottom;
            } else {
                top = insets.getSystemWindowInsetTop();
                bottom = insets.getSystemWindowInsetBottom();
            }
            v.setPadding(pad, top + dp(8), pad, bottom + dp(12));
            return insets;
        });

        // Header: device name + status, and the menu
        LinearLayout header = new LinearLayout(this);
        header.setGravity(Gravity.CENTER_VERTICAL);
        statusDot = new View(this);
        GradientDrawable dotBg = new GradientDrawable();
        dotBg.setShape(GradientDrawable.OVAL);
        dotBg.setColor(DIM);
        statusDot.setBackground(dotBg);
        header.addView(statusDot, new LinearLayout.LayoutParams(dp(10), dp(10)));
        deviceLabel = new TextView(this);
        deviceLabel.setTextColor(TEXT);
        deviceLabel.setTextSize(17);
        deviceLabel.setPadding(dp(10), dp(12), dp(10), dp(12));
        deviceLabel.setText("Choose a TV");
        deviceLabel.setOnClickListener(v -> showDevicePicker());
        header.addView(deviceLabel, new LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1));
        TextView menu = new TextView(this);
        menu.setText("\u22EE");
        menu.setTextColor(TEXT);
        menu.setTextSize(24);
        menu.setPadding(dp(14), dp(4), dp(4), dp(4));
        menu.setContentDescription("Menu");
        menu.setOnClickListener(this::showMenu);
        header.addView(menu);
        root.addView(header, new LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT));

        LinearLayout body = new LinearLayout(this);
        body.setOrientation(LinearLayout.VERTICAL);
        body.setGravity(Gravity.CENTER_HORIZONTAL);
        ScrollView scroll = new ScrollView(this);
        scroll.setFillViewport(true);
        scroll.addView(body);
        root.addView(scroll, new LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, 0, 1));

        // Power / voice search / input
        LinearLayout top = row();
        top.addView(roundButton(R.drawable.ic_power, "Power", KeyEvent.KEYCODE_POWER, false, 0xFF3A2A2E));
        top.addView(spacer(1));
        micButton = micButton();
        top.addView(micButton);
        top.addView(spacer(1));
        top.addView(roundButton(R.drawable.ic_input, "Input", KeyEvent.KEYCODE_TV_INPUT, false, BUTTON));
        body.addView(top, rowParams(dp(8)));

        voiceLabel = new TextView(this);
        voiceLabel.setTextColor(DIM);
        voiceLabel.setTextSize(13);
        voiceLabel.setGravity(Gravity.CENTER);
        voiceLabel.setText(VOICE_HINT);
        body.addView(voiceLabel, rowParams(dp(6)));

        // D-pad
        DpadView dpad = new DpadView(this);
        dpad.setListener(new DpadView.Listener() {
            public void onPress(int key) { pressKey(key, key != KeyEvent.KEYCODE_DPAD_CENTER); }
            public void onRelease(int key) { releaseKey(); }
        });
        LinearLayout.LayoutParams dp = new LinearLayout.LayoutParams(dp(290), dp(290));
        dp.topMargin = dp(8);
        dp.gravity = Gravity.CENTER_HORIZONTAL;
        body.addView(dpad, dp);

        // Back / Home / Play-pause
        LinearLayout nav = row();
        nav.addView(roundButton(R.drawable.ic_back, "Back", KeyEvent.KEYCODE_BACK, false, BUTTON));
        nav.addView(spacer(1));
        nav.addView(roundButton(R.drawable.ic_home, "Home", KeyEvent.KEYCODE_HOME, false, BUTTON));
        nav.addView(spacer(1));
        nav.addView(roundButton(R.drawable.ic_play_pause, "Play or pause", KeyEvent.KEYCODE_MEDIA_PLAY_PAUSE, false, BUTTON));
        body.addView(nav, rowParams(dp(26)));

        // Volume
        LinearLayout vol = row();
        vol.addView(holdButton(R.drawable.ic_volume_down, "Volume down", KeyEvent.KEYCODE_VOLUME_DOWN));
        vol.addView(spacer(1));
        vol.addView(roundButton(R.drawable.ic_volume_off, "Mute", KeyEvent.KEYCODE_VOLUME_MUTE, false, BUTTON));
        vol.addView(spacer(1));
        vol.addView(holdButton(R.drawable.ic_volume_up, "Volume up", KeyEvent.KEYCODE_VOLUME_UP));
        body.addView(vol, rowParams(dp(18)));

        volumeLabel = new TextView(this);
        volumeLabel.setTextColor(DIM);
        volumeLabel.setTextSize(13);
        volumeLabel.setGravity(Gravity.CENTER);
        body.addView(volumeLabel, rowParams(dp(8)));

        // App shortcuts
        LinearLayout apps = row();
        apps.addView(appButton("YouTube", 0xFFE62117, "https://www.youtube.com"));
        apps.addView(spacer(0.25f));
        apps.addView(appButton("NETFLIX", 0xFF000000, "https://www.netflix.com/title"));
        body.addView(apps, rowParams(dp(16)));

        return root;
    }

    private LinearLayout row() {
        LinearLayout r = new LinearLayout(this);
        r.setGravity(Gravity.CENTER);
        r.setPadding(dp(16), 0, dp(16), 0);
        return r;
    }

    private LinearLayout.LayoutParams rowParams(int topMargin) {
        LinearLayout.LayoutParams p = new LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT);
        p.topMargin = topMargin;
        return p;
    }

    private View spacer(float weight) {
        View v = new View(this);
        v.setLayoutParams(new LinearLayout.LayoutParams(0, 1, weight));
        return v;
    }

    private View roundButton(int icon, String label, int keyCode, boolean repeats, int color) {
        FrameLayout f = new FrameLayout(this);
        GradientDrawable bg = new GradientDrawable();
        bg.setShape(GradientDrawable.OVAL);
        bg.setColor(color);
        f.setBackground(bg);
        f.setContentDescription(label);
        ImageView iv = new ImageView(this);
        iv.setImageResource(icon);
        iv.setColorFilter(TEXT);
        f.addView(iv, new FrameLayout.LayoutParams(dp(28), dp(28), Gravity.CENTER));
        f.setLayoutParams(new LinearLayout.LayoutParams(dp(68), dp(68)));
        f.setOnTouchListener((v, e) -> {
            if (e.getActionMasked() == MotionEvent.ACTION_DOWN) {
                v.setAlpha(0.6f);
                v.performHapticFeedback(HapticFeedbackConstants.VIRTUAL_KEY);
                pressKey(keyCode, repeats);
            } else if (e.getActionMasked() == MotionEvent.ACTION_UP || e.getActionMasked() == MotionEvent.ACTION_CANCEL) {
                v.setAlpha(1f);
                releaseKey();
                if (e.getActionMasked() == MotionEvent.ACTION_UP) v.performClick();
            }
            return true;
        });
        return f;
    }

    /**
     * Volume buttons behave like a physical remote: key down when pressed, key up when released.
     * One tap is one step and holding lets the Chromecast repeat at its own pace.
     * (Sending a lone "short press" for volume made some TVs ramp straight to 0 or max.)
     */
    private View holdButton(int icon, String label, int keyCode) {
        View v = roundButton(icon, label, keyCode, false, BUTTON);
        v.setOnTouchListener((view, e) -> {
            int a = e.getActionMasked();
            if (a == MotionEvent.ACTION_DOWN) {
                view.setAlpha(0.6f);
                view.performHapticFeedback(HapticFeedbackConstants.VIRTUAL_KEY);
                keyDown(keyCode);
            } else if (a == MotionEvent.ACTION_UP || a == MotionEvent.ACTION_CANCEL) {
                view.setAlpha(1f);
                keyUp(keyCode);
                if (a == MotionEvent.ACTION_UP) view.performClick();
            }
            return true;
        });
        return v;
    }

    private int downKey;
    private final Runnable releaseStuckKey = () -> { if (downKey != 0) keyUp(downKey); };

    private boolean volumeTapMode() {
        return prefs.getInt("volumeMode", 0) == 1;
    }

    private void keyDown(int keyCode) {
        if (!requireConnection()) return;
        if (volumeTapMode()) {
            remote.sendKey(keyCode, RemoteClient.DIRECTION_SHORT);
            return;
        }
        if (downKey != 0) keyUp(downKey);
        downKey = keyCode;
        remote.sendKey(keyCode, RemoteClient.DIRECTION_START_LONG);
        // Never leave a key held on the TV, even if we miss the release.
        main.postDelayed(releaseStuckKey, 8000);
    }

    private void keyUp(int keyCode) {
        main.removeCallbacks(releaseStuckKey);
        if (downKey != keyCode) return;
        downKey = 0;
        if (remote != null && remote.isActive()) remote.sendKey(keyCode, RemoteClient.DIRECTION_END_LONG);
    }

    private View appButton(String label, int color, String link) {
        TextView t = new TextView(this);
        t.setText(label);
        t.setTextColor(Color.WHITE);
        t.setTextSize(16);
        t.setTypeface(t.getTypeface(), android.graphics.Typeface.BOLD);
        t.setGravity(Gravity.CENTER);
        GradientDrawable bg = new GradientDrawable();
        bg.setCornerRadius(dp(28));
        bg.setColor(color);
        bg.setStroke(dp(1), 0xFF3A3F47);
        t.setBackground(bg);
        t.setLayoutParams(new LinearLayout.LayoutParams(0, dp(52), 1));
        t.setOnClickListener(v -> {
            v.performHapticFeedback(HapticFeedbackConstants.VIRTUAL_KEY);
            if (requireConnection()) remote.launchApp(link);
        });
        return t;
    }

    private void showMenu(View anchor) {
        PopupMenu m = new PopupMenu(this, anchor);
        m.getMenu().add(0, 1, 0, "Choose TV");
        m.getMenu().add(0, 2, 1, "Pair again");
        m.getMenu().add(0, 3, 2, "Check for updates");
        m.getMenu().add(0, 5, 3, "Volume button mode");
        m.getMenu().add(0, 6, 4, "Connection log");
        m.getMenu().add(0, 4, 5, "About");
        m.setOnMenuItemClickListener(item -> {
            switch (item.getItemId()) {
                case 1: showDevicePicker(); break;
                case 2: {
                    String host = prefs.getString("host", null);
                    if (host == null) showDevicePicker(); else startPairing(host);
                    break;
                }
                case 3: checkForUpdates(true); break;
                case 5: chooseVolumeMode(); break;
                case 6: showLog(); break;
                case 4: new AlertDialog.Builder(this)
                        .setTitle("Cast Remote " + versionName())
                        .setMessage("A remote for Chromecast with Google TV and other Google TV / Android TV devices. "
                                + "Your phone and TV must be on the same Wi-Fi network."
                                + (BuildConfig.UPDATE_REPO.isEmpty() ? "" : "\n\nUpdates: github.com/" + BuildConfig.UPDATE_REPO))
                        .setPositiveButton("OK", null)
                        .show();
                    break;
            }
            return true;
        });
        m.show();
    }

    private void chooseVolumeMode() {
        String[] modes = {
                "Press and release (like the physical remote)",
                "Single tap (one press per tap, holding does nothing extra)"
        };
        new AlertDialog.Builder(this)
                .setTitle("Volume button mode")
                .setSingleChoiceItems(modes, prefs.getInt("volumeMode", 0), (d, which) -> {
                    prefs.edit().putInt("volumeMode", which).apply();
                    ConnectionLog.add("volume mode -> " + (which == 0 ? "press and release" : "single tap"));
                    d.dismiss();
                })
                .setNegativeButton("Cancel", null)
                .show();
    }

    private void showLog() {
        TextView t = new TextView(this);
        t.setText(ConnectionLog.dump());
        t.setTextIsSelectable(true);
        t.setTypeface(android.graphics.Typeface.MONOSPACE);
        t.setTextSize(11);
        t.setPadding(dp(16), dp(8), dp(16), dp(8));
        ScrollView sv = new ScrollView(this);
        sv.addView(t);
        sv.post(() -> sv.fullScroll(View.FOCUS_DOWN));
        new AlertDialog.Builder(this)
                .setTitle("Connection log")
                .setView(sv)
                .setPositiveButton("Copy", (d, w) -> {
                    android.content.ClipboardManager cm = (android.content.ClipboardManager) getSystemService(CLIPBOARD_SERVICE);
                    cm.setPrimaryClip(android.content.ClipData.newPlainText("Cast Remote log",
                            "Cast Remote " + versionName() + " on " + Build.MANUFACTURER + " " + Build.MODEL + "\n" + ConnectionLog.dump()));
                    toast("Log copied");
                })
                .setNeutralButton("Clear", (d, w) -> ConnectionLog.clear())
                .setNegativeButton("Close", null)
                .show();
    }

    // ---------------- Keys ----------------

    private void pressKey(int keyCode, boolean repeats) {
        if (!requireConnection()) return;
        sendKey(keyCode);
        if (repeats) {
            heldKey = keyCode;
            main.postDelayed(repeat, 400);
        }
    }

    private void releaseKey() {
        heldKey = 0;
        main.removeCallbacks(repeat);
    }

    private void sendKey(int keyCode) {
        if (remote != null && remote.isActive()) remote.sendKey(keyCode, RemoteClient.DIRECTION_SHORT);
    }

    private boolean requireConnection() {
        if (remote != null && remote.isActive()) return true;
        String host = prefs.getString("host", null);
        if (host == null) showDevicePicker();
        else {
            toast("Connecting to your TV…");
            connect(host);
        }
        return false;
    }

    // Let the phone's hardware volume keys control the TV while the app is open.
    @Override
    public boolean onKeyDown(int keyCode, KeyEvent event) {
        if ((keyCode == KeyEvent.KEYCODE_VOLUME_UP || keyCode == KeyEvent.KEYCODE_VOLUME_DOWN)
                && remote != null && remote.isActive()) {
            if (event.getRepeatCount() == 0) keyDown(keyCode);
            return true;
        }
        return super.onKeyDown(keyCode, event);
    }

    @Override
    public boolean onKeyUp(int keyCode, KeyEvent event) {
        if ((keyCode == KeyEvent.KEYCODE_VOLUME_UP || keyCode == KeyEvent.KEYCODE_VOLUME_DOWN)
                && remote != null && remote.isActive()) {
            keyUp(keyCode);
            return true;
        }
        return super.onKeyUp(keyCode, event);
    }

    // ---------------- Voice search ----------------

    /** Hold to talk and release to send, or tap to start and tap again to send. */
    private View micButton() {
        View v = roundButton(R.drawable.ic_mic, "Voice search", 0, false, BUTTON);
        long[] startedAt = {0};
        v.setOnTouchListener((view, e) -> {
            int a = e.getActionMasked();
            if (a == MotionEvent.ACTION_DOWN) {
                // Keep the hold going if the finger drifts, instead of scrolling the page.
                view.getParent().requestDisallowInterceptTouchEvent(true);
                view.performHapticFeedback(HapticFeedbackConstants.VIRTUAL_KEY);
                startedAt[0] = voice == null ? e.getEventTime() : 0;
                toggleVoice();
            } else if (a == MotionEvent.ACTION_UP || a == MotionEvent.ACTION_CANCEL) {
                boolean held = startedAt[0] != 0 && e.getEventTime() - startedAt[0] > 500;
                if (held && voice != null) voice.finish();
            }
            return true;
        });
        v.setOnClickListener(view -> toggleVoice()); // screen readers click without touching
        return v;
    }

    private void toggleVoice() {
        if (voice != null) {
            voice.finish();
            return;
        }
        if (!requireConnection()) return;
        if (!tvSupportsVoice) {
            toast("This TV doesn't accept voice search from phones");
            return;
        }
        if (checkSelfPermission(Manifest.permission.RECORD_AUDIO) != PackageManager.PERMISSION_GRANTED) {
            requestPermissions(new String[]{Manifest.permission.RECORD_AUDIO}, 1);
            return;
        }
        voice = new VoiceSession(remote, new PhoneMicrophone(), new VoiceSession.Listener() {
            @Override public void onListening() {
                main.post(() -> showVoice("Listening…", LISTENING));
            }

            @Override public void onSent() {
                main.post(() -> showVoice("Searching…", BUTTON));
            }

            @Override public void onEnded(VoiceSession.End reason) {
                main.post(() -> {
                    voice = null;
                    showVoice(VOICE_HINT, BUTTON);
                    if (reason == VoiceSession.End.MIC_FAILED) {
                        toast("Couldn't use the phone's microphone. Another app may be using it.");
                    } else if (reason == VoiceSession.End.TV_DID_NOT_ANSWER) {
                        toast("The TV didn't start voice search. Check that it's on and try again.");
                    }
                });
            }
        });
        showVoice("Starting voice search…", LISTENING);
        voice.start();
    }

    private void showVoice(String text, int buttonColor) {
        voiceLabel.setText(text);
        ((GradientDrawable) micButton.getBackground()).setColor(buttonColor);
    }

    @Override
    public void onRequestPermissionsResult(int requestCode, String[] permissions, int[] results) {
        if (results.length == 0) return;
        toast(results[0] == PackageManager.PERMISSION_GRANTED
                ? "Microphone ready. Hold the mic button and speak."
                : "Voice search needs the microphone. Allow it in the phone's settings for Cast Remote.");
    }

    // ---------------- Connection ----------------

    private void connect(String host) {
        if (remote != null) remote.close();
        setStatus(prefs.getString("name", host), false);
        remote = new RemoteClient(host, certs, this);
        io.execute(() -> {
            try { certs.load(); } catch (Exception ignored) {}
            remote.connect();
        });
    }

    @Override
    public void onConnected() {
        main.post(() -> setStatus(prefs.getString("name", prefs.getString("host", "TV")), true));
    }

    @Override
    public void onDisconnected(Exception error, boolean needsPairing) {
        main.post(() -> {
            setStatus(prefs.getString("name", prefs.getString("host", "TV")), false);
            String host = prefs.getString("host", null);
            if (host == null) return;
            if (needsPairing) {
                if (!pairingInProgress && resumed) startPairing(host);
            } else if (resumed) {
                toast("Couldn't reach the TV. Tap its name to pick it again.");
            }
        });
    }

    @Override
    public void onFeatures(int supportedByTv) {
        boolean volumeOk = (supportedByTv & RemoteClient.FEATURE_VOLUME) != 0;
        boolean voiceOk = (supportedByTv & RemoteClient.FEATURE_VOICE) != 0;
        main.post(() -> {
            tvSupportsVoice = voiceOk;
            tvSupportsVolume = volumeOk;
            if (!volumeOk) volumeLabel.setText("This TV isn't accepting volume from phones. On the TV: Settings → Remotes & Accessories → Volume control → CEC, then restart the Chromecast.");
        });
    }

    @Override
    public void onVolume(int level, int max, boolean muted) {
        main.post(() -> {
            if (tvSupportsVolume) volumeLabel.setText(muted ? "Muted" : "Volume " + level + " / " + max);
        });
    }

    private void setStatus(String name, boolean connected) {
        deviceLabel.setText(name);
        ((GradientDrawable) statusDot.getBackground()).setColor(connected ? 0xFF34C759 : DIM);
    }

    // ---------------- Device picker ----------------

    private void showDevicePicker() {
        List<String> names = new ArrayList<>();
        List<String> hosts = new ArrayList<>();
        ArrayAdapter<String> adapter = new ArrayAdapter<>(this, android.R.layout.simple_list_item_1, names);
        TvDiscovery discovery = new TvDiscovery(this, (name, host) -> {
            if (hosts.contains(host)) return;
            hosts.add(host);
            names.add(name + "\n" + host);
            adapter.notifyDataSetChanged();
        });
        AlertDialog d = new AlertDialog.Builder(this)
                .setTitle("Searching for TVs on your Wi-Fi…")
                .setAdapter(adapter, (dlg, which) -> chooseDevice(names.get(which).split("\n")[0], hosts.get(which)))
                .setNeutralButton("Enter IP address", (dlg, w) -> askForIp())
                .setNegativeButton("Cancel", null)
                .create();
        d.setOnDismissListener(x -> discovery.stop());
        d.show();
        discovery.start();
    }

    private void askForIp() {
        EditText input = new EditText(this);
        input.setHint("192.168.1.50");
        input.setInputType(InputType.TYPE_CLASS_PHONE);
        input.setText(prefs.getString("host", ""));
        FrameLayout wrap = new FrameLayout(this);
        wrap.setPadding(dp(20), dp(8), dp(20), 0);
        wrap.addView(input);
        new AlertDialog.Builder(this)
                .setTitle("TV's IP address")
                .setMessage("On the TV: Settings → Network & Internet → your network.")
                .setView(wrap)
                .setPositiveButton("Connect", (d, w) -> {
                    String ip = input.getText().toString().trim();
                    if (!ip.isEmpty()) chooseDevice(ip, ip);
                })
                .setNegativeButton("Cancel", null)
                .show();
    }

    private void chooseDevice(String name, String host) {
        prefs.edit().putString("host", host).putString("name", name).apply();
        connect(host);
    }

    // ---------------- Pairing ----------------

    private void startPairing(String host) {
        if (remote != null) remote.close();
        pairingInProgress = true;
        String clientName = Build.MODEL == null ? "Phone" : Build.MODEL;
        PairingClient pairing = new PairingClient(host, certs, clientName);
        AlertDialog waiting = new AlertDialog.Builder(this)
                .setTitle("Pairing")
                .setMessage("Asking the TV for a code…")
                .setCancelable(false)
                .setNegativeButton("Cancel", (d, w) -> { pairing.close(); pairingInProgress = false; })
                .show();
        io.execute(() -> {
            try {
                pairing.start();
                main.post(() -> { waiting.dismiss(); askForCode(host, pairing, null); });
            } catch (Exception e) {
                pairing.close();
                main.post(() -> {
                    waiting.dismiss();
                    pairingInProgress = false;
                    showError("Couldn't start pairing", e);
                });
            }
        });
    }

    private void askForCode(String host, PairingClient pairing, String error) {
        EditText input = new EditText(this);
        input.setHint("Code on your TV");
        input.setInputType(InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_FLAG_CAP_CHARACTERS | InputType.TYPE_TEXT_FLAG_NO_SUGGESTIONS);
        input.setFilters(new InputFilter[]{new InputFilter.LengthFilter(6), new InputFilter.AllCaps()});
        input.setTextSize(24);
        input.setGravity(Gravity.CENTER);
        FrameLayout wrap = new FrameLayout(this);
        wrap.setPadding(dp(20), dp(8), dp(20), 0);
        wrap.addView(input);
        new AlertDialog.Builder(this)
                .setTitle("Enter the code on your TV")
                .setMessage(error != null ? error : "Type the 6-character code shown on the TV screen.")
                .setView(wrap)
                .setCancelable(false)
                .setPositiveButton("Pair", (d, w) -> {
                    String code = input.getText().toString();
                    io.execute(() -> {
                        try {
                            pairing.finish(code);
                            pairing.close();
                            main.post(() -> {
                                pairingInProgress = false;
                                toast("Paired");
                                connect(host);
                            });
                        } catch (IllegalArgumentException e) {
                            // Wrong code typed: the session is still open, ask again.
                            main.post(() -> askForCode(host, pairing, e.getMessage() + ". Try again."));
                        } catch (Exception e) {
                            pairing.close();
                            main.post(() -> {
                                pairingInProgress = false;
                                showError("Pairing failed", e);
                            });
                        }
                    });
                })
                .setNegativeButton("Cancel", (d, w) -> { pairing.close(); pairingInProgress = false; })
                .show();
        input.requestFocus();
    }

    // ---------------- Updates ----------------

    private String versionName() {
        try {
            return getPackageManager().getPackageInfo(getPackageName(), 0).versionName;
        } catch (PackageManager.NameNotFoundException e) {
            return "?";
        }
    }

    private void checkForUpdates(boolean manual) {
        String current = versionName();
        io.execute(() -> {
            try {
                UpdateChecker.Update u = UpdateChecker.check(BuildConfig.UPDATE_REPO, current);
                prefs.edit().putLong("lastUpdateCheck", System.currentTimeMillis()).apply();
                main.post(() -> {
                    if (u == null) {
                        if (manual) toast("You have the latest version (" + current + ")");
                        return;
                    }
                    if (!manual && u.version.equals(prefs.getString("skippedVersion", ""))) return;
                    String url = u.apkUrl != null ? u.apkUrl : u.pageUrl;
                    new AlertDialog.Builder(this)
                            .setTitle("Update available: " + u.version)
                            .setMessage((u.notes.isEmpty() ? "" : u.notes + "\n\n")
                                    + "The new APK will download in your browser. Open it to install over this version.")
                            .setPositiveButton("Download", (d, w) -> startActivity(new Intent(Intent.ACTION_VIEW, Uri.parse(url))))
                            .setNeutralButton("Skip this version", (d, w) -> prefs.edit().putString("skippedVersion", u.version).apply())
                            .setNegativeButton("Later", null)
                            .show();
                });
            } catch (Exception e) {
                if (manual) toast("Couldn't check for updates: " + e.getMessage());
            }
        });
    }

    // ---------------- Helpers ----------------

    private void showError(String title, Exception e) {
        String msg = e.getMessage() != null ? e.getMessage() : e.getClass().getSimpleName();
        new AlertDialog.Builder(this)
                .setTitle(title)
                .setMessage(msg + "\n\nMake sure the phone and TV are on the same Wi-Fi network and the TV is on.")
                .setPositiveButton("OK", null)
                .show();
    }

    private void toast(String s) {
        main.post(() -> Toast.makeText(this, s, Toast.LENGTH_SHORT).show());
    }
}
