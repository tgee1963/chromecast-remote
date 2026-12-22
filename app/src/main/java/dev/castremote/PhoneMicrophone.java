package dev.castremote;

import android.annotation.SuppressLint;
import android.media.AudioFormat;
import android.media.AudioRecord;
import android.media.MediaRecorder;

/** The phone's microphone, in the format the TV wants. Needs the RECORD_AUDIO permission. */
final class PhoneMicrophone implements VoiceSession.Microphone {
    private AudioRecord record;

    @SuppressLint("MissingPermission") // MainActivity asks before starting a session
    @Override
    public void start() {
        int min = AudioRecord.getMinBufferSize(VoiceSession.SAMPLE_RATE,
                AudioFormat.CHANNEL_IN_MONO, AudioFormat.ENCODING_PCM_16BIT);
        record = new AudioRecord(MediaRecorder.AudioSource.VOICE_RECOGNITION, VoiceSession.SAMPLE_RATE,
                AudioFormat.CHANNEL_IN_MONO, AudioFormat.ENCODING_PCM_16BIT,
                Math.max(min, 2 * VoiceSession.CHUNK_BYTES));
        if (record.getState() != AudioRecord.STATE_INITIALIZED) throw new IllegalStateException("Microphone unavailable");
        record.startRecording();
        if (record.getRecordingState() != AudioRecord.RECORDSTATE_RECORDING) throw new IllegalStateException("Microphone in use");
    }

    @Override
    public int read(byte[] buffer) {
        return record.read(buffer, 0, buffer.length);
    }

    @Override
    public void stop() {
        if (record != null) record.release();
        record = null;
    }
}
