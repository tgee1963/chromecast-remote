package dev.castremote;

import android.content.Context;
import android.graphics.Canvas;
import android.graphics.Paint;
import android.graphics.RectF;
import android.view.HapticFeedbackConstants;
import android.view.KeyEvent;
import android.view.MotionEvent;
import android.view.View;

/** Round directional pad with a center OK button, like the Chromecast remote. */
final class DpadView extends View {
    interface Listener {
        void onPress(int keyCode);
        void onRelease(int keyCode);
    }

    private final Paint ring = new Paint(Paint.ANTI_ALIAS_FLAG);
    private final Paint center = new Paint(Paint.ANTI_ALIAS_FLAG);
    private final Paint highlight = new Paint(Paint.ANTI_ALIAS_FLAG);
    private final Paint dot = new Paint(Paint.ANTI_ALIAS_FLAG);
    private final RectF oval = new RectF();
    private Listener listener;
    private int pressed = 0;

    DpadView(Context c) {
        super(c);
        ring.setColor(0xFF2B2F36);
        center.setColor(0xFF3C424B);
        highlight.setColor(0xFF4F5866);
        dot.setColor(0xFFB8C0CC);
        setContentDescription("Directional pad");
    }

    void setListener(Listener l) {
        listener = l;
    }

    @Override
    protected void onMeasure(int w, int h) {
        int size = Math.min(MeasureSpec.getSize(w), MeasureSpec.getSize(h));
        if (MeasureSpec.getMode(h) == MeasureSpec.UNSPECIFIED) size = MeasureSpec.getSize(w);
        setMeasuredDimension(size, size);
    }

    private float outerR() { return getWidth() / 2f - 2; }
    private float innerR() { return outerR() * 0.42f; }

    @Override
    protected void onDraw(Canvas c) {
        float cx = getWidth() / 2f, cy = getHeight() / 2f, r = outerR();
        c.drawCircle(cx, cy, r, ring);
        oval.set(cx - r, cy - r, cx + r, cy + r);
        if (pressed != 0 && pressed != KeyEvent.KEYCODE_DPAD_CENTER) {
            float start = pressed == KeyEvent.KEYCODE_DPAD_RIGHT ? -45
                    : pressed == KeyEvent.KEYCODE_DPAD_DOWN ? 45
                    : pressed == KeyEvent.KEYCODE_DPAD_LEFT ? 135 : 225;
            c.drawArc(oval, start, 90, true, highlight);
        }
        c.drawCircle(cx, cy, innerR() + 6, ring);
        c.drawCircle(cx, cy, innerR(), pressed == KeyEvent.KEYCODE_DPAD_CENTER ? highlight : center);
        float d = (r + innerR()) / 2f, dr = r * 0.035f;
        c.drawCircle(cx, cy - d, dr, dot);
        c.drawCircle(cx, cy + d, dr, dot);
        c.drawCircle(cx - d, cy, dr, dot);
        c.drawCircle(cx + d, cy, dr, dot);
    }

    @Override
    public boolean onTouchEvent(MotionEvent e) {
        switch (e.getActionMasked()) {
            case MotionEvent.ACTION_DOWN: {
                int key = keyAt(e.getX(), e.getY());
                if (key == 0) return false;
                pressed = key;
                performHapticFeedback(HapticFeedbackConstants.VIRTUAL_KEY);
                if (listener != null) listener.onPress(key);
                invalidate();
                return true;
            }
            case MotionEvent.ACTION_UP:
            case MotionEvent.ACTION_CANCEL:
                if (pressed != 0 && listener != null) listener.onRelease(pressed);
                pressed = 0;
                invalidate();
                return true;
        }
        return true;
    }

    private int keyAt(float x, float y) {
        float dx = x - getWidth() / 2f, dy = y - getHeight() / 2f;
        double dist = Math.hypot(dx, dy);
        if (dist > outerR()) return 0;
        if (dist < innerR()) return KeyEvent.KEYCODE_DPAD_CENTER;
        if (Math.abs(dx) > Math.abs(dy)) return dx > 0 ? KeyEvent.KEYCODE_DPAD_RIGHT : KeyEvent.KEYCODE_DPAD_LEFT;
        return dy > 0 ? KeyEvent.KEYCODE_DPAD_DOWN : KeyEvent.KEYCODE_DPAD_UP;
    }
}
