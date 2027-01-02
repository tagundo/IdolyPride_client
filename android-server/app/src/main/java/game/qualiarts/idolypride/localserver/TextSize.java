package game.qualiarts.idolypride.localserver;

import android.content.Context;
import android.content.res.Configuration;

/** The size of the letters in the menu of the server and in the outfit editor, on top of that of the device. */
final class TextSize {
    static final String PERCENT = "text_size_percent";
    static final int[] CHOICES = {85, 100, 115, 130, 150};

    static int percent(Context context) {
        int value = context.getSharedPreferences(MainActivity.SERVER_PREFS, Context.MODE_PRIVATE).getInt(PERCENT, 100);
        return Math.max(CHOICES[0], Math.min(CHOICES[CHOICES.length - 1], value));
    }

    /** ``base`` with letters of the chosen size, for ``attachBaseContext``. */
    static Context apply(Context base) {
        int percent = percent(base);
        if (percent == 100) return base;
        Configuration changed = new Configuration(base.getResources().getConfiguration());
        changed.fontScale = changed.fontScale * percent / 100f;
        return base.createConfigurationContext(changed);
    }

    /** The place of a saved value among the choices. */
    static int place(int[] choices, int value) {
        int best = 0;
        for (int i = 1; i < choices.length; i++) if (Math.abs(choices[i] - value) < Math.abs(choices[best] - value)) best = i;
        return best;
    }

    private TextSize() {}
}
