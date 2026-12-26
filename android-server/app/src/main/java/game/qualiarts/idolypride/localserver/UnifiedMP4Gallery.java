package game.qualiarts.idolypride.localserver;

import android.content.ContentResolver;
import android.content.ContentValues;
import android.content.Context;
import android.database.Cursor;
import android.net.Uri;
import android.os.Build;
import android.os.Environment;
import android.provider.MediaStore;
import java.io.File;
import java.io.FileInputStream;
import java.io.IOException;
import java.io.OutputStream;

/** Copies a finished video to Movies/IdolyPride, where the gallery shows it. Needs no permission from Android 10 on. */
final class UnifiedMP4Gallery {
    static final String FOLDER = Environment.DIRECTORY_MOVIES + "/IdolyPride";
    private static final long SPARE_BYTES = 256L << 20; // The next video of the list is being written meanwhile.
    private UnifiedMP4Gallery() {}

    static boolean available() { return Build.VERSION.SDK_INT >= 29; }

    /** Returns the name the gallery gave the copy. The copy is invisible until it is complete. */
    static String copy(Context context, File source, String name) throws IOException {
        long expected = source.length();
        if (!available() || source.getUsableSpace() < expected + SPARE_BYTES) throw new IOException("No room for a gallery copy");
        ContentResolver resolver = context.getContentResolver();
        ContentValues values = new ContentValues();
        values.put(MediaStore.MediaColumns.DISPLAY_NAME, name);
        values.put(MediaStore.MediaColumns.MIME_TYPE, "video/mp4");
        values.put(MediaStore.MediaColumns.RELATIVE_PATH, FOLDER);
        values.put(MediaStore.MediaColumns.IS_PENDING, 1);
        Uri destination = resolver.insert(MediaStore.Video.Media.EXTERNAL_CONTENT_URI, values);
        if (destination == null) throw new IOException("Gallery entry unavailable");
        boolean complete = false;
        try {
            long copied = 0;
            try (FileInputStream input = new FileInputStream(source); OutputStream output = resolver.openOutputStream(destination, "w")) {
                if (output == null) throw new IOException("Gallery output unavailable");
                byte[] buffer = new byte[1 << 18];
                for (int read; (read = input.read(buffer)) != -1; copied += read) output.write(buffer, 0, read);
                output.flush();
            }
            if (copied != expected) throw new IOException("Completed file changed");
            ContentValues visible = new ContentValues();
            visible.put(MediaStore.MediaColumns.IS_PENDING, 0);
            if (resolver.update(destination, visible, null, null) != 1) throw new IOException("Gallery entry not published");
            complete = true;
        } finally {
            if (!complete) try { resolver.delete(destination, null, null); }
            catch (RuntimeException unavailable) { /* Android itself removes an unfinished entry later. */ }
        }
        // The gallery numbers a second video of the same name.
        try (Cursor row = resolver.query(destination, new String[] {MediaStore.MediaColumns.DISPLAY_NAME}, null, null, null)) {
            if (row != null && row.moveToFirst() && row.getString(0) != null) return row.getString(0);
        } catch (RuntimeException unavailable) { /* The requested name is close enough. */ }
        return name;
    }
}
