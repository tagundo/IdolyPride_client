package game.qualiarts.idolypride.localserver;

import android.app.Activity;
import android.content.Intent;
import android.graphics.Bitmap;
import android.net.Uri;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.view.View;
import android.view.ViewGroup;
import android.webkit.JavascriptInterface;
import android.webkit.ValueCallback;
import android.webkit.WebChromeClient;
import android.webkit.WebResourceError;
import android.webkit.WebResourceRequest;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.FrameLayout;
import android.widget.TextView;
import android.widget.Toast;

import java.io.InputStream;
import java.io.OutputStream;
import java.net.HttpURLConnection;
import java.net.URL;

/** Shows the outfit editor, a page of the local server. Only that page is ever opened here. */
public final class ModEditorActivity extends Activity {
    private static final String ROOT = "http://127.0.0.1:8080/client/mods/";
    private static final int CHOOSE = 7401, SAVE = 7402;
    private static final long RETRY_MS = 1000;
    private final Handler handler = new Handler(Looper.getMainLooper());
    private WebView web;
    private TextView waiting;
    private boolean failed;
    private ValueCallback<Uri[]> chooser;
    private String pendingSave;

    @Override protected void attachBaseContext(android.content.Context base) { super.attachBaseContext(TextSize.apply(base)); }

    @Override protected void onCreate(Bundle saved) {
        super.onCreate(saved);
        if (saved != null) pendingSave = saved.getString("save");
        FrameLayout frame = new FrameLayout(this);
        web = new WebView(this);
        web.getSettings().setJavaScriptEnabled(true);
        web.getSettings().setAllowFileAccess(false);
        web.getSettings().setTextZoom(TextSize.percent(this)); // The page follows the letters of the server menu, not those of the device.
        web.addJavascriptInterface(new Bridge(), "IdolyMods");
        web.setWebViewClient(new WebViewClient() {
            @Override public boolean shouldOverrideUrlLoading(WebView view, WebResourceRequest request) {
                return !request.getUrl().toString().startsWith(ROOT + "app/");
            }
            @Override public void onPageStarted(WebView view, String url, Bitmap icon) { failed = false; }
            @Override public void onReceivedError(WebView view, WebResourceRequest request, WebResourceError error) {
                if (!request.isForMainFrame()) return;
                failed = true; showWaiting(true); handler.postDelayed(ModEditorActivity.this::open, RETRY_MS);
            }
            @Override public void onPageFinished(WebView view, String url) { if (!failed) showWaiting(false); }
            @Override public boolean onRenderProcessGone(WebView view, android.webkit.RenderProcessGoneDetail detail) {
                // The system took the memory of the page. The game in the same app must go on.
                Toast.makeText(ModEditorActivity.this, R.string.mods_page_gone, Toast.LENGTH_LONG).show(); finish(); return true;
            }
        });
        web.setWebChromeClient(new WebChromeClient() {
            @Override public boolean onShowFileChooser(WebView view, ValueCallback<Uri[]> callback, FileChooserParams params) {
                if (chooser != null) chooser.onReceiveValue(null);
                chooser = callback;
                boolean picture = params.getAcceptTypes().length > 0 && params.getAcceptTypes()[0].startsWith("image/");
                Intent intent = new Intent(Intent.ACTION_OPEN_DOCUMENT).addCategory(Intent.CATEGORY_OPENABLE).setType(picture ? "image/*" : "*/*");
                try { startActivityForResult(intent, CHOOSE); }
                catch (android.content.ActivityNotFoundException error) { chooser = null; callback.onReceiveValue(null); }
                return true;
            }
        });
        frame.addView(web, new FrameLayout.LayoutParams(-1, -1));
        waiting = new TextView(this);
        waiting.setText(R.string.mods_waiting); waiting.setTextSize(16); waiting.setGravity(android.view.Gravity.CENTER);
        int space = Math.round(24 * getResources().getDisplayMetrics().density); waiting.setPadding(space, space, space, space);
        waiting.setBackgroundColor(0xfff4f5f9); waiting.setTextColor(0xff1b1e28); waiting.setClickable(true);
        frame.addView(waiting, new FrameLayout.LayoutParams(-1, -1));
        frame.setOnApplyWindowInsetsListener((view, insets) -> {
            view.setPadding(insets.getSystemWindowInsetLeft(), insets.getSystemWindowInsetTop(), insets.getSystemWindowInsetRight(), insets.getSystemWindowInsetBottom());
            return insets;
        });
        setContentView(frame); open();
    }

    private void open() {
        if (isFinishing() || web == null) return;
        String language = getResources().getConfiguration().getLocales().get(0).getLanguage();
        web.loadUrl(ROOT + "app/?lang=" + ("ja".equals(language) || "en".equals(language) ? language : "ko"));
    }

    private void showWaiting(boolean shown) { waiting.setVisibility(shown ? View.VISIBLE : View.GONE); }

    /** What the page may ask of the app: to keep a file that the server has ready. */
    private final class Bridge {
        @JavascriptInterface public void save(String name, String url) {
            if (name == null || url == null || !(url.startsWith(ROOT + "export/") || url.startsWith(ROOT + "share/"))) return;
            String safe = name.replaceAll("[\\\\/:*?\"<>|\\p{Cntrl}]+", "_");
            handler.post(() -> {
                if (isFinishing()) return;
                pendingSave = url;
                Intent intent = new Intent(Intent.ACTION_CREATE_DOCUMENT).addCategory(Intent.CATEGORY_OPENABLE)
                        .setType(safe.endsWith(".png") ? "image/png" : safe.endsWith(".glb") ? "model/gltf-binary"
                                : safe.endsWith(".fbx") ? "application/octet-stream" : "application/zip").putExtra(Intent.EXTRA_TITLE, safe);
                try { startActivityForResult(intent, SAVE); }
                catch (android.content.ActivityNotFoundException error) { pendingSave = null; tell(R.string.mods_save_failed); }
            });
        }
    }

    @Override protected void onSaveInstanceState(Bundle state) { super.onSaveInstanceState(state); state.putString("save", pendingSave); }

    @Override protected void onActivityResult(int request, int result, Intent data) {
        super.onActivityResult(request, result, data);
        Uri uri = result == RESULT_OK && data != null ? data.getData() : null;
        if (request == CHOOSE && chooser != null) { chooser.onReceiveValue(uri == null ? null : new Uri[]{uri}); chooser = null; }
        if (request == SAVE) { String url = pendingSave; pendingSave = null; if (uri != null && url != null) copy(url, uri); }
    }

    private void copy(String url, Uri uri) {
        android.content.Context context = getApplicationContext();
        new Thread(() -> {
            boolean done = false; HttpURLConnection connection = null;
            try {
                connection = (HttpURLConnection) new URL(url).openConnection();
                connection.setConnectTimeout(5000); connection.setReadTimeout(30000);
                long expected = connection.getContentLengthLong(), copied = 0;
                if (connection.getResponseCode() == 200 && expected > 0) try (InputStream input = connection.getInputStream();
                        OutputStream output = context.getContentResolver().openOutputStream(uri, "wt")) {
                    byte[] buffer = new byte[64 * 1024];
                    for (int count; (count = input.read(buffer)) > 0; copied += count) output.write(buffer, 0, count);
                    done = copied == expected;
                }
            } catch (java.io.IOException | RuntimeException error) {
                done = false;
            } finally {
                if (connection != null) connection.disconnect();
            }
            if (!done) try { android.provider.DocumentsContract.deleteDocument(context.getContentResolver(), uri); } catch (Exception ignored) { /* An incomplete file stays; the message says so. */ }
            tell(done ? R.string.mods_saved : R.string.mods_save_failed);
        }, "idoly-mod-save").start();
    }

    private void tell(int message) { handler.post(() -> Toast.makeText(getApplicationContext(), message, Toast.LENGTH_LONG).show()); }

    @SuppressWarnings("deprecation")
    @Override public void onBackPressed() {
        if (web == null || waiting.getVisibility() == View.VISIBLE) { super.onBackPressed(); return; }
        web.evaluateJavascript("window.editorBack ? window.editorBack() : false", used -> { if (!"true".equals(used)) finish(); });
    }

    @Override protected void onDestroy() {
        handler.removeCallbacksAndMessages(null);
        if (chooser != null) { chooser.onReceiveValue(null); chooser = null; }
        if (web != null) { ((ViewGroup) web.getParent()).removeView(web); web.destroy(); web = null; }
        super.onDestroy();
    }
}
