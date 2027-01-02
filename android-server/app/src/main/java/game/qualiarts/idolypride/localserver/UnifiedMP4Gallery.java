package game.qualiarts.idolypride.localserver;

import android.content.ContentResolver;
import android.content.ContentValues;
import android.content.Context;
import android.content.Intent;
import android.database.Cursor;
import android.net.Uri;
import android.os.Build;
import android.os.Environment;
import android.provider.DocumentsContract;
import android.provider.MediaStore;
import java.io.File;
import java.io.FileInputStream;
import java.io.IOException;
import java.io.OutputStream;

/** Copies a finished video to Movies/IdolyPride, where the gallery shows it, or to a folder that the owner chose. Needs no permission from Android 10 on. */
final class UnifiedMP4Gallery {
    static final String FOLDER = Environment.DIRECTORY_MOVIES + "/IdolyPride";
    private static final long SPARE_BYTES = 256L << 20; // The next video of the list is being written meanwhile.
    private UnifiedMP4Gallery() {}

    static boolean available() { return Build.VERSION.SDK_INT >= 29; }
    /** Before Android 10 only a chosen folder can be written to without a permission. */
    static boolean hasPlace(Context context) { return available() || folder(context) != null; }

    /** The chosen folder, or null for the gallery. */
    static Uri folder(Context context) {
        String saved = context.getSharedPreferences("mp4_export", Context.MODE_PRIVATE).getString("save_folder", "");
        return saved.isEmpty() ? null : Uri.parse(saved);
    }

    /** Keeps the right to write there, also after a restart. ``null`` goes back to the gallery. */
    static boolean setFolder(Context context, Uri tree) {
        ContentResolver resolver = context.getContentResolver();
        int rights = Intent.FLAG_GRANT_READ_URI_PERMISSION | Intent.FLAG_GRANT_WRITE_URI_PERMISSION;
        Uri before = folder(context);
        if (tree != null) try { resolver.takePersistableUriPermission(tree, rights); }
        catch (RuntimeException refused) { return false; }
        context.getSharedPreferences("mp4_export", Context.MODE_PRIVATE).edit().putString("save_folder", tree == null ? "" : tree.toString())
                .putString("save_folder_name", tree == null ? "" : folderName(resolver, tree)).apply();
        if (before != null && !before.equals(tree)) try { resolver.releasePersistableUriPermission(before, rights); }
        catch (RuntimeException gone) { /* The folder or its card is not there any more. */ }
        return true;
    }

    /** What to call the place in the menu; empty while there is none. */
    static String place(Context context) {
        return folder(context) == null ? available() ? FOLDER : "" : context.getSharedPreferences("mp4_export", Context.MODE_PRIVATE).getString("save_folder_name", "");
    }

    private static String folderName(ContentResolver resolver, Uri tree) {
        String id = DocumentsContract.getTreeDocumentId(tree), shown = null;
        try { shown = shownName(resolver, DocumentsContract.buildDocumentUriUsingTree(tree, id), DocumentsContract.Document.COLUMN_DISPLAY_NAME); }
        catch (RuntimeException unavailable) { /* The address ends in the name on most devices. */ }
        return shown != null ? shown : id.substring(Math.max(id.lastIndexOf('/'), id.lastIndexOf(':')) + 1);
    }

    /** Returns the name the gallery gave the copy. The copy is invisible until it is complete. */
    static String copy(Context context, File source, String name) throws IOException {
        Uri tree = folder(context);
        if (tree != null) return place(context) + "/" + copyInto(context.getContentResolver(), tree, source, name);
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
            write(resolver, destination, source);
            ContentValues visible = new ContentValues();
            visible.put(MediaStore.MediaColumns.IS_PENDING, 0);
            if (resolver.update(destination, visible, null, null) != 1) throw new IOException("Gallery entry not published");
            complete = true;
        } finally {
            if (!complete) try { resolver.delete(destination, null, null); }
            catch (RuntimeException unavailable) { /* Android itself removes an unfinished entry later. */ }
        }
        // The gallery numbers a second video of the same name.
        return nameOf(resolver, destination, MediaStore.MediaColumns.DISPLAY_NAME, name);
    }

    /** A folder has no way to hide an unfinished file, so it ends in ".part" until it is whole. */
    private static String copyInto(ContentResolver resolver, Uri tree, File source, String name) throws IOException {
        Uri parent = DocumentsContract.buildDocumentUriUsingTree(tree, DocumentsContract.getTreeDocumentId(tree)), file = null;
        boolean complete = false;
        try {
            file = DocumentsContract.createDocument(resolver, parent, "application/octet-stream", name + ".part");
            if (file == null) throw new IOException("Chosen folder unavailable");
            write(resolver, file, source);
            Uri renamed = null;
            try { renamed = DocumentsContract.renameDocument(resolver, file, name); }
            catch (IOException | RuntimeException unsupported) { /* Some cloud folders cannot rename. */ }
            if (renamed == null) { // Once more, under its final name.
                delete(resolver, file);
                file = DocumentsContract.createDocument(resolver, parent, "video/mp4", name);
                if (file == null) throw new IOException("Chosen folder unavailable");
                write(resolver, file, source);
            } else file = renamed;
            complete = true;
            return nameOf(resolver, file, DocumentsContract.Document.COLUMN_DISPLAY_NAME, name);
        } finally { if (!complete && file != null) delete(resolver, file); }
    }

    private static void write(ContentResolver resolver, Uri destination, File source) throws IOException {
        long expected = source.length(), copied = 0;
        try (FileInputStream input = new FileInputStream(source); OutputStream output = resolver.openOutputStream(destination, "w")) {
            if (output == null) throw new IOException("Output unavailable");
            byte[] buffer = new byte[1 << 18];
            for (int read; (read = input.read(buffer)) != -1; copied += read) output.write(buffer, 0, read);
            output.flush();
        }
        if (copied != expected) throw new IOException("Completed file changed");
    }

    private static void delete(ContentResolver resolver, Uri file) {
        try { DocumentsContract.deleteDocument(resolver, file); }
        catch (IOException | RuntimeException unavailable) { /* Its name still says that it is not whole. */ }
    }

    private static String shownName(ContentResolver resolver, Uri file, String column) {
        try (Cursor row = resolver.query(file, new String[] {column}, null, null, null)) {
            return row != null && row.moveToFirst() ? row.getString(0) : null;
        }
    }

    private static String nameOf(ContentResolver resolver, Uri file, String column, String wanted) {
        try { String shown = shownName(resolver, file, column); if (shown != null) return shown; }
        catch (RuntimeException unavailable) { /* The requested name is close enough. */ }
        return wanted;
    }
}
