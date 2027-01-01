package app.atom.tablet;

import android.content.Context;
import android.speech.tts.TextToSpeech;
import android.speech.tts.UtteranceProgressListener;

import java.util.ArrayList;
import java.util.List;
import java.util.Locale;
import java.util.function.BiConsumer;

/** Reads replies with a voice that is stored on the tablet, so the words aren't sent anywhere. Starts on first use. */
final class Voice {
    private final Context context;
    private final BiConsumer<String, String> tell;
    private final List<String[]> early = new ArrayList<>();
    private TextToSpeech speech;
    private boolean ready, broken;
    private float pace = 1;

    Voice(Context context, BiConsumer<String, String> tell) {
        this.context = context;
        this.tell = tell;
    }

    synchronized void say(String id, String words) {
        if (broken) {
            tell.accept(id, "end");
        } else if (ready) {
            if (speech.speak(words, TextToSpeech.QUEUE_ADD, null, id) != TextToSpeech.SUCCESS) tell.accept(id, "end");
        } else {
            early.add(new String[] {id, words});
            if (speech == null) speech = new TextToSpeech(context, this::started);
        }
    }

    /** How fast to speak. 1 is normal, 2 is twice as fast. */
    synchronized void pace(double wanted) {
        pace = (float) Math.max(0.5, Math.min(4, wanted));
        if (ready) speech.setSpeechRate(pace);
    }

    synchronized void hush() {
        early.clear();
        if (ready) speech.stop();
    }

    synchronized void close() {
        if (speech != null) speech.shutdown();
        broken = true;
    }

    private synchronized void started(int status) {
        android.speech.tts.Voice voice = status == TextToSpeech.SUCCESS ? best() : null;
        broken |= voice == null;
        if (!broken) {
            speech.setVoice(voice);
            speech.setSpeechRate(pace);
            speech.setOnUtteranceProgressListener(new UtteranceProgressListener() {
                @Override public void onStart(String id) { tell.accept(id, "start"); }
                @Override public void onDone(String id) { tell.accept(id, "end"); }
                @Override public void onStop(String id, boolean cut) { tell.accept(id, "end"); }
                @Override public void onError(String id) { tell.accept(id, "end"); }
            });
            ready = true;
        }
        for (String[] one : early) say(one[0], one[1]);
        early.clear();
    }

    private android.speech.tts.Voice best() {
        android.speech.tts.Voice best = speech.getDefaultVoice();
        if (usable(best)) return best;
        best = null;
        if (speech.getVoices() == null) return null;
        for (android.speech.tts.Voice voice : speech.getVoices()) {
            if (usable(voice) && (best == null || voice.getQuality() > best.getQuality())) best = voice;
        }
        return best;
    }

    private static boolean usable(android.speech.tts.Voice voice) {
        return voice != null && !voice.isNetworkConnectionRequired()
                && voice.getLocale().getLanguage().equals(Locale.ENGLISH.getLanguage())
                && !voice.getFeatures().contains(TextToSpeech.Engine.KEY_FEATURE_NOT_INSTALLED);
    }
}
