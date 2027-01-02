package game.qualiarts.idolypride.localserver;

/**
 * Decides when a server that nobody uses stops. The times come from a clock that goes on while the device sleeps,
 * and the game counts as used by the number of its requests, which needs no clock of its own.
 */
final class AutoStop {
    static final String MINUTES = "auto_stop_minutes";
    static final int[] CHOICES = {0, 5, 10, 15, 30, 60, 120, 360, 720};
    static final int MOST = 10080;
    private static final long GAP_MS = 60_000L;
    private long active, asked, requests;

    AutoStop(long now) { active = asked = now; }

    /** ``used``: somebody looks at the app, or it still has work to do. 0 minutes never stops. */
    boolean due(int minutes, long now, boolean used, long total) {
        if (used || total != requests || minutes <= 0) active = now;
        requests = total;
        long limit = Math.min(Math.max(minutes, 0), MOST) * 60_000L;
        // The device slept: whoever woke it may be on the way back to the game.
        if (now - asked > GAP_MS) active = Math.max(active, now - limit + GAP_MS);
        asked = now;
        return minutes > 0 && now - active >= limit;
    }
}
