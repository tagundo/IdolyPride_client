package game.qualiarts.idolypride.localserver;

import java.util.LinkedHashMap;
import java.util.Map;

/** What each exported file shows and where its gallery copy is. The app-private file keeps its random name. */
final class Mp4OutputNames {
    interface Store { String read(); void write(String value); }
    static final class Row {
        final String title, gallery;
        final int width, height, fps;
        Row(String title, int width, int height, int fps, String gallery) {
            this.title = title; this.width = width; this.height = height; this.fps = fps; this.gallery = gallery;
        }
        /** Made while the gallery was wanted, and not copied yet. A video of an older version never is. */
        boolean awaitsGallery() { return gallery.equals(WANTED); }
        /** The name of the gallery copy, or empty. */
        String galleryName() { return awaitsGallery() ? "" : gallery; }
        /** "Title 1920x1080 60fps.mp4"; the title alone would not tell two exports of a song apart. */
        String fileName() {
            StringBuilder name = new StringBuilder(fileTitle(title));
            if (width > 0 && height > 0) name.append(' ').append(width).append('x').append(height);
            if (fps > 0) name.append(' ').append(fps).append("fps");
            return name.append(".mp4").toString();
        }
    }
    private static final String WANTED = "?";
    private static final int LIMIT = 256, TITLE_BYTES = 160;
    private final Store store;
    private final LinkedHashMap<String, Row> rows = new LinkedHashMap<>();

    Mp4OutputNames(Store store) {
        this.store = store;
        String saved = store.read();
        if (saved != null) for (String line : saved.split("\n")) {
            String[] cell = line.split("\t", -1);
            if (cell.length != 6 || !validId(cell[0])) continue;
            try {
                rows.put(cell[0], new Row(cell[5], Integer.parseInt(cell[1]), Integer.parseInt(cell[2]),
                        Integer.parseInt(cell[3]), cell[4]));
            } catch (NumberFormatException invalid) { /* That video is offered under its random name. */ }
        }
        trim();
    }

    synchronized Row row(String id) { return id == null ? null : rows.get(id); }

    synchronized void note(String id, String title, long width, long height, long fps, boolean wantsGallery) {
        if (!validId(id)) return;
        Row old = rows.get(id);
        String shown = clean(title);
        Row next = new Row(shown.isEmpty() && old != null ? old.title : shown, bounded(width, old == null ? 0 : old.width),
                bounded(height, old == null ? 0 : old.height), bounded(fps, old == null ? 0 : old.fps),
                old != null && !old.gallery.isEmpty() ? old.gallery : wantsGallery ? WANTED : "");
        if (old != null && old.title.equals(next.title) && old.width == next.width && old.height == next.height
                && old.fps == next.fps && old.gallery.equals(next.gallery)) return;
        rows.put(id, next); trim(); persist();
    }

    synchronized void copied(String id, String galleryName) {
        Row old = row(id); String name = clean(galleryName);
        if (old == null || name.isEmpty()) return;
        rows.put(id, new Row(old.title, old.width, old.height, old.fps, name)); persist();
    }

    synchronized void forget(String id) { if (id != null && rows.remove(id) != null) persist(); }

    /** Keeps the title readable; only what a file name cannot hold becomes a space. */
    static String fileTitle(String title) {
        StringBuilder safe = new StringBuilder();
        int bytes = 0;
        for (int at = 0, width; at < title.length(); at += width) {
            int value = title.codePointAt(at); width = Character.charCount(value);
            if (Character.isISOControl(value) || value < 128 && "\\/:*?\"<>|".indexOf(value) >= 0
                    || value >= 0xd800 && value <= 0xdfff || value == 0x2028 || value == 0x2029) value = ' ';
            if (value == ' ' && (safe.length() == 0 || safe.charAt(safe.length() - 1) == ' ')) continue;
            bytes += value < 0x80 ? 1 : value < 0x800 ? 2 : value < 0x10000 ? 3 : 4;
            if (bytes > TITLE_BYTES) break;
            safe.appendCodePoint(value);
        }
        int start = 0, end = safe.length();
        while (start < end && ". ".indexOf(safe.charAt(start)) >= 0) start++;
        while (end > start && ". ".indexOf(safe.charAt(end - 1)) >= 0) end--;
        return start == end ? "IDOLY PRIDE MV" : safe.substring(start, end);
    }

    private static String clean(String value) {
        return value == null || value.length() > 400 ? "" : value.replaceAll("[\\p{Cntrl}]", " ").trim();
    }
    private static int bounded(long value, int fallback) { return value > 0 && value <= 16384 ? (int) value : fallback; }
    private static boolean validId(String id) { return id != null && id.matches("[A-Za-z0-9_-]{1,80}"); }
    private void trim() {
        while (rows.size() > LIMIT) rows.remove(rows.keySet().iterator().next());
    }
    private void persist() {
        StringBuilder text = new StringBuilder();
        for (Map.Entry<String, Row> entry : rows.entrySet()) {
            Row row = entry.getValue();
            if (text.length() > 0) text.append('\n');
            text.append(entry.getKey()).append('\t').append(row.width).append('\t').append(row.height).append('\t')
                    .append(row.fps).append('\t').append(row.gallery).append('\t').append(row.title);
        }
        store.write(text.toString());
    }
}
