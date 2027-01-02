package game.qualiarts.idolypride.localserver;

import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.app.Service;
import android.content.Intent;
import android.content.Context;
import android.net.Uri;
import android.widget.Toast;
import android.content.pm.ServiceInfo;
import android.os.Build;
import android.os.Handler;
import android.os.IBinder;
import android.os.Looper;
import android.os.SystemClock;
import android.os.Environment;
import java.io.File;
import android.util.Log;

import com.chaquo.python.PyObject;
import com.chaquo.python.Python;
import com.chaquo.python.android.AndroidPlatform;

import org.json.JSONObject;
import org.json.JSONArray;

import java.io.OutputStream;
import java.io.IOException;
import java.nio.charset.StandardCharsets;

import java.util.ArrayDeque;
import java.util.ArrayList;
import java.util.List;
import java.util.concurrent.CopyOnWriteArrayList;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.RejectedExecutionException;
import java.util.concurrent.atomic.AtomicBoolean;

/** Owns one embedded Python server and serializes its start/stop lifecycle. */
public final class ServerService extends Service {
    public static final String ACTION_START = "game.qualiarts.idolypride.localserver.START";
    public static final String ACTION_STOP = "game.qualiarts.idolypride.localserver.STOP";
    private static final String CHANNEL = "local-server";
    private static final int NOTIFICATION_ID = 50051;
    private static final int LOG_LIMIT = 400;
    private static final Object PYTHON_LOCK = new Object();
    /** A module of the embedded Python, which starts with the first one. Not for the main thread. */
    static PyObject pythonModule(Context application, String name) {
        synchronized (PYTHON_LOCK) {
            if (!Python.isStarted()) Python.start(new AndroidPlatform(application));
            return Python.getInstance().getModule(name);
        }
    }
    private static final Handler MAIN = new Handler(Looper.getMainLooper());
    private static final CopyOnWriteArrayList<Observer> OBSERVERS = new CopyOnWriteArrayList<>();
    private static final ArrayDeque<String> LOGS = new ArrayDeque<>();
    private static volatile StatusText status = new StatusText(R.string.status_stopped);
    private static volatile boolean running = false;
    private static volatile boolean busy = false;
    private static volatile String runtimeDetails = "{}";
    private static volatile long runtimeDetailsReceivedAt;
    private static volatile String lastDiagnostics = "{}";
    private static volatile ServerService activeService;
    private static final AtomicBoolean EXPORT_BUSY = new AtomicBoolean(false);
    private static final ExecutorService EXPORT_IO = Executors.newSingleThreadExecutor(task -> {
        Thread thread = new Thread(task, "diagnostic-export");
        thread.setDaemon(true);
        return thread;
    });

    private static final AtomicBoolean ACCOUNT_BUSY = new AtomicBoolean(false);
    private static final ExecutorService ACCOUNT_IO = Executors.newSingleThreadExecutor(task -> {
        Thread thread = new Thread(task, "account-management"); thread.setDaemon(true); return thread;
    });

    private static final AtomicBoolean OFFICIAL_BUSY = new AtomicBoolean(false);
    private static final ExecutorService OFFICIAL_IO = Executors.newSingleThreadExecutor(task -> {
        Thread thread = new Thread(task, "official-account-transfer"); thread.setDaemon(true); return thread;
    });

    private static final AtomicBoolean EVENTS_BUSY = new AtomicBoolean(false);
    private static final ExecutorService EVENTS_IO = Executors.newSingleThreadExecutor(task -> {
        Thread thread = new Thread(task, "event-settings"); thread.setDaemon(true); return thread;
    });

    private final ExecutorService worker = Executors.newSingleThreadExecutor();
    private final AtomicBoolean stopQueued = new AtomicBoolean(false);
    private final AtomicBoolean startQueued = new AtomicBoolean(false);
    private PyObject runtime;
    private volatile boolean destroyed = false;
    private final AtomicBoolean pollQueued = new AtomicBoolean(false);
    private final AtomicBoolean resourceCancelQueued = new AtomicBoolean(false);
    private final Runnable pollState = () -> queuePoll();

    /** Resolve service state using the receiving screen locale, never a cached label. */
    public static final class StatusText {
        private final int resourceId;
        private final Object[] formatArgs;

        StatusText(int resourceId, Object... formatArgs) {
            if (resourceId == 0) throw new IllegalArgumentException("Status resource required");
            this.resourceId = resourceId;
            this.formatArgs = formatArgs.clone();
            for (Object argument : this.formatArgs) {
                if (argument != null && !(argument instanceof String) && !(argument instanceof Integer)
                        && !(argument instanceof Long) && !(argument instanceof Double) && !(argument instanceof Float)
                        && !(argument instanceof Short) && !(argument instanceof Byte) && !(argument instanceof Boolean)
                        && !(argument instanceof Character))
                    throw new IllegalArgumentException("Status arguments must be immutable");
            }
        }

        String render(Context context) {
            return context.getString(resourceId, formatArgs.clone());
        }
    }

    public interface Observer {
        void onServerChanged(StatusText state, boolean isRunning, boolean isBusy, List<String> logs, String detailsJson);
    }

    /** Advances only for a validated Python status response, never a log replay. */
    static long runtimeDetailsReceivedAt() { return runtimeDetailsReceivedAt; }

    static boolean resourceServerRunning() {
        ServerService service = activeService;
        return running && !busy && service != null && !service.destroyed && !service.stopQueued.get();
    }
    static String effectiveLanguage() {
        if (!resourceServerRunning()) return "";
        try {
            JSONObject language = new JSONObject(runtimeDetails).optJSONObject("language");
            return language == null ? "" : language.optString("effective_language", "");
        } catch (org.json.JSONException invalid) { return ""; }
    }
    static void resourceTransferChanged() { dispatch(); }
    /** Called only by the app-context resource I/O worker, not the lifecycle worker. */
    static String importResourceFd(int fd, String platform) throws IOException {
        ServerService service = activeService;
        if (!resourceServerRunning() || service == null || service.runtime == null || fd < 0 || !ResourceTransfers.platform(platform))
            throw new IOException("Resource server unavailable");
        return service.runtime.callAttr("import_resources_fd", fd, platform).toString();
    }
    static void cancelResourceJob(String identifier) {
        ResourceTransfers.cancelLocal();
        ServerService service = activeService;
        if (identifier == null || !identifier.matches("[A-Za-z0-9_-]{1,64}") || service == null
                || service.destroyed || !service.resourceCancelQueued.compareAndSet(false, true)) return;
        try {
            service.worker.execute(() -> {
                try { if (service.runtime != null) service.runtime.callAttr("cancel_resource_job", identifier); }
                catch (Exception error) { Log.w("IdolyLocalServer", "Resource cancellation unavailable: " + error.getClass().getSimpleName()); }
                finally { service.resourceCancelQueued.set(false); dispatch(); }
            });
        } catch (RejectedExecutionException stopped) { service.resourceCancelQueued.set(false); }
    }


    public interface AccountCallback {
        void completed(JSONObject result);
        default void progress(String phase, long bytes, long total) {}
    }

    static boolean isManagingAccounts() { return ACCOUNT_BUSY.get(); }

    private static JSONObject accountFailure(String code) {
        JSONObject result = new JSONObject();
        try { result.put("schema", 1).put("ok", false).put("error", code); }
        catch (org.json.JSONException impossible) { throw new IllegalStateException(impossible); }
        return result;
    }

    /** Native controls only. File I/O and Python account operations never run on the UI thread. */
    static void manageAccounts(Context context, String action, JSONObject payload, AccountCallback callback) {
        accountTask(context, action, payload, null, null, null, callback);
    }

    static void previewAccountDocument(Context context, Uri source, AccountCallback callback) {
        accountTask(context, "accounts_preview", new JSONObject(), source, null, null, callback);
    }

    static void saveAccountDocument(Context context, Uri destination, JSONObject receipt, AccountCallback callback) {
        accountTask(context, "accounts_save_document", receipt, null, destination, receipt.optString("path"), callback);
    }

    static void discardAccountDocument(Context context, String path) {
        Context application = context.getApplicationContext();
        ACCOUNT_IO.execute(() -> AccountTransfers.discardExport(application, path));
    }

    private static void accountTask(Context context, String action, JSONObject payload, Uri input,
                                    Uri output, String exportPath, AccountCallback callback) {
        Context application = context.getApplicationContext();
        if (busy || !ACCOUNT_BUSY.compareAndSet(false, true)) {
            MAIN.post(() -> callback.completed(accountFailure("account_operation_busy")));
            return;
        }
        final String encodedRequest = payload == null ? "{}" : payload.toString();
        dispatch();
        ACCOUNT_IO.execute(() -> {
            JSONObject result;
            File staged = null;
            String request = encodedRequest;
            AccountTransfers.Progress progress = (phase, bytes, total) ->
                    MAIN.post(() -> callback.progress(phase, bytes, total));
            try {
                if (output != null) {
                    JSONObject receipt = new JSONObject(encodedRequest);
                    AccountTransfers.save(application, output, exportPath, receipt.optLong("bytes", -1), receipt.optString("sha256"), progress);
                    result = new JSONObject().put("schema", 1).put("ok", true).put("action", action);
                } else {
                    if (input != null) {
                        staged = AccountTransfers.stage(application, input, progress);
                        request = new JSONObject().put("path", staged.getAbsolutePath()).toString();
                    }
                    PyObject module;
                    synchronized (PYTHON_LOCK) {
                        if (!Python.isStarted()) Python.start(new AndroidPlatform(application));
                        module = Python.getInstance().getModule("android_server_runtime");
                    }
                    MAIN.post(() -> callback.progress("preparing", 0, 0));
                    String value = module.callAttr("management_command_json",
                            application.getFilesDir().getAbsolutePath(), action, request, application.getAssets()).toString();
                    if (value.length() > 2 * 1024 * 1024) throw new IOException("Account response unavailable");
                    result = new JSONObject(value);
                }
            } catch (Exception error) {
                Log.w("IdolyLocalServer", "Account operation failed: " + error.getClass().getSimpleName());
                String code = error instanceof AccountTransfers.Failure ? ((AccountTransfers.Failure) error).code
                        : error instanceof SecurityException ? "account_document_permission"
                        : error instanceof IOException ? "account_document_io" : "account_operation_failed";
                result = accountFailure(code);
            } finally {
                if (staged != null) staged.delete();
                ACCOUNT_BUSY.set(false);
            }
            JSONObject completed = result;
            MAIN.post(() -> callback.completed(completed));
            dispatch();
        });
    }

    static boolean isImportingOfficial() { return OFFICIAL_BUSY.get(); }

    /** Credentials travel only through this worker, never runtimeDetails, logs or exports. */
    static void officialImport(Context context, String action, JSONObject payload, AccountCallback callback) {
        Context application = context.getApplicationContext();
        if (!OFFICIAL_BUSY.compareAndSet(false, true)) {
            if (payload != null) { payload.remove("password"); payload.remove("user_id"); }
            MAIN.post(() -> callback.completed(accountFailure("official_operation_busy")));
            return;
        }
        // Release the mutable request and the worker's serialized reference as soon
        // as Python has copied/validated the one-shot transfer credentials.
        final String[] request = {payload == null ? "{}" : payload.toString()};
        if (payload != null) { payload.remove("password"); payload.remove("user_id"); }
        try {
            OFFICIAL_IO.execute(() -> {
                JSONObject result;
                try {
                    PyObject module;
                    synchronized (PYTHON_LOCK) {
                        if (!Python.isStarted()) Python.start(new AndroidPlatform(application));
                        module = Python.getInstance().getModule("android_server_runtime");
                    }
                    String raw = module.callAttr("official_command_json", application.getFilesDir().getAbsolutePath(),
                            action, request[0], application.getAssets()).toString();
                    if (raw.length() > 2 * 1024 * 1024) throw new IOException("Official response unavailable");
                    result = new JSONObject(raw);
                } catch (Exception ignored) {
                    // Exception text and stack traces may contain transfer inputs.
                    result = accountFailure("official_operation_failed");
                } finally {
                    request[0] = null;
                    OFFICIAL_BUSY.set(false);
                }
                JSONObject completed = result;
                MAIN.post(() -> callback.completed(completed));
            });
        } catch (RejectedExecutionException ignored) {
            request[0] = null; OFFICIAL_BUSY.set(false);
            MAIN.post(() -> callback.completed(accountFailure("official_operation_failed")));
        }
    }

    static boolean isManagingEventSettings() { return EVENTS_BUSY.get(); }

    /** Direct native settings: background JSON I/O, no HTTP admin or lifecycle action. */
    static void manageEventSettings(Context context, String action, JSONObject payload, AccountCallback callback) {
        Context application = context.getApplicationContext();
        if (!EVENTS_BUSY.compareAndSet(false, true)) {
            MAIN.post(() -> callback.completed(accountFailure("event_settings_busy"))); return;
        }
        final String request = payload == null ? "{}" : payload.toString();
        try { EVENTS_IO.execute(() -> {
            JSONObject result;
            try {
                PyObject module;
                synchronized (PYTHON_LOCK) {
                    if (!Python.isStarted()) Python.start(new AndroidPlatform(application));
                    module = Python.getInstance().getModule("android_server_runtime");
                }
                String raw = module.callAttr("management_command_json", application.getFilesDir().getAbsolutePath(),
                        action, request).toString();
                if (raw.length() > 2 * 1024 * 1024) throw new IOException("Settings response unavailable");
                result = new JSONObject(raw);
            } catch (Exception ignored) { result = accountFailure("event_settings_io"); }
            finally { EVENTS_BUSY.set(false); }
            JSONObject completed = result; MAIN.post(() -> callback.completed(completed)); dispatch();
        }); } catch (RejectedExecutionException ignored) {
            EVENTS_BUSY.set(false); MAIN.post(() -> callback.completed(accountFailure("event_settings_busy"))); dispatch();
        }
    }

    public static void observe(Observer observer) {
        OBSERVERS.addIfAbsent(observer);
        dispatch();
    }

    public static void removeObserver(Observer observer) {
        OBSERVERS.remove(observer);
    }

    private static void dispatch() {
        final List<String> snapshot;
        synchronized (LOGS) {
            snapshot = new ArrayList<>(LOGS);
        }
        final StatusText currentStatus = status;
        final boolean currentRunning = running;
        final boolean currentBusy = busy;
        final String currentDetails = runtimeDetails;
        MAIN.post(() -> {
            for (Observer observer : OBSERVERS) {
                observer.onServerChanged(currentStatus, currentRunning, currentBusy, snapshot, currentDetails);
            }
        });
    }

    private static void state(int resourceId, boolean isRunning, boolean isBusy, Object... formatArgs) {
        status = new StatusText(resourceId, formatArgs);
        running = isRunning;
        busy = isBusy;
        dispatch();
    }

    private static void appendLog(String message) {
        if (message == null || message.isEmpty()) return;
        synchronized (LOGS) {
            for (String line : message.split("\\r?\\n")) {
                if (line.isEmpty()) continue;
                LOGS.addLast(line.length() > 2000 ? line.substring(0, 2000) : line);
                while (LOGS.size() > LOG_LIMIT) LOGS.removeFirst();
            }
        }
        dispatch();
    }

    /** Called by the Python runtime. No request bodies or credentials belong here. */
    public static final class LogCallback {
        public void log(String message) { appendLog(message); }
    }

    @Override public void onCreate() {
        super.onCreate();
        UnifiedRuntime.installResources(this);
        activeService = this;
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
            NotificationChannel channel = new NotificationChannel(CHANNEL,
                    getString(R.string.notification_channel), NotificationManager.IMPORTANCE_LOW);
            getSystemService(NotificationManager.class).createNotificationChannel(channel);
        }
    }

    private Notification notification() {
        int flags = PendingIntent.FLAG_UPDATE_CURRENT | PendingIntent.FLAG_IMMUTABLE;
        PendingIntent open = PendingIntent.getActivity(this, 0,
                new Intent(this, MainActivity.class), flags);
        PendingIntent stop = PendingIntent.getService(this, 1,
                new Intent(this, ServerService.class).setAction(ACTION_STOP), flags);
        return new Notification.Builder(this, CHANNEL)
                .setSmallIcon(UnifiedRuntime.notificationIcon(this, R.drawable.ic_server))
                .setContentTitle(getString(R.string.app_name))
                .setContentText(getString(R.string.notification_text))
                .setContentIntent(open)
                .setOngoing(true)
                .setOnlyAlertOnce(true)
                .addAction(new Notification.Action.Builder(null, getString(R.string.stop_server), stop).build())
                .build();
    }

    private void foreground() {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
            startForeground(NOTIFICATION_ID, notification(), ServiceInfo.FOREGROUND_SERVICE_TYPE_DATA_SYNC);
        } else {
            startForeground(NOTIFICATION_ID, notification());
        }
    }

    @Override public int onStartCommand(Intent intent, int flags, int startId) {
        String action = intent == null ? null : intent.getAction();
        if (ACTION_STOP.equals(action)) {
            queueStop(true);
            return START_NOT_STICKY;
        }
        if (!ACTION_START.equals(action)) {
            stopSelf();
            return START_NOT_STICKY;
        }
        final boolean experimentalMainLive = getSharedPreferences(MainActivity.SERVER_PREFS, MODE_PRIVATE)
                .getBoolean(MainActivity.EXPERIMENTAL_MAIN_LIVE, false);
        final boolean downloadMissingResources = getSharedPreferences(MainActivity.SERVER_PREFS, MODE_PRIVATE)
                .getBoolean(MainActivity.DOWNLOAD_MISSING_RESOURCES, true);
        final boolean mediaMode = getSharedPreferences(MainActivity.SERVER_PREFS, MODE_PRIVATE)
                .getBoolean(MainActivity.MEDIA_MODE, false);
        final String remoteAddress = getSharedPreferences(MainActivity.SERVER_PREFS, MODE_PRIVATE).getString(MainActivity.REMOTE_ADDRESS, "");
        final String remotePassword = getSharedPreferences(MainActivity.SERVER_PREFS, MODE_PRIVATE).getString(MainActivity.REMOTE_PASSWORD, "");
        final boolean publicDownloads = getSharedPreferences(MainActivity.SERVER_PREFS, MODE_PRIVATE)
                .getBoolean(MainActivity.RESOURCE_PUBLIC_DOWNLOADS, true);
        foreground();
        watch(this); sleeping = false;
        if (!startQueued.compareAndSet(false, true)) return START_NOT_STICKY;
        runtimeDetails = "{}";
        state(R.string.status_starting, false, true);
        appendLog("서버 데이터를 준비하고 있습니다.");
        worker.execute(() -> {
            if (stopQueued.get()) return;
            try {
                String resourceCacheDirectory = null;
                if (UnifiedRuntime.isEnabled(this)) {
                    resourceCacheDirectory = UnifiedRuntime.resourceDirectory(this, getFilesDir()).getAbsolutePath();
                } else if (publicDownloads) {
                    boolean permission = Build.VERSION.SDK_INT >= 30 && Environment.isExternalStorageManager();
                    if (ResourceTransfers.storageAccess(Build.VERSION.SDK_INT, true, permission) != ResourceTransfers.STORAGE_DOWNLOADS)
                        throw new SecurityException("Downloads storage permission is required");
                    resourceCacheDirectory = ResourceTransfers.publicCachePath(
                            Environment.getExternalStoragePublicDirectory(Environment.DIRECTORY_DOWNLOADS));
                }
                synchronized (PYTHON_LOCK) {
                    if (!Python.isStarted()) Python.start(new AndroidPlatform(getApplicationContext()));
                }
                runtime = Python.getInstance().getModule("android_server_runtime");
                runtime.callAttr("start", getFilesDir().getAbsolutePath(), getAssets(), new LogCallback(),
                        getApplicationInfo().nativeLibraryDir, experimentalMainLive, downloadMissingResources, mediaMode, resourceCacheDirectory,
                        UnifiedRuntime.isEnabled(this) ? getFilesDir().getAbsolutePath() : null, remoteAddress, remotePassword);
                if (UnifiedRuntime.isEnabled(this)) {
                    boolean shared = UnifiedSharedResources.prepare(getApplicationContext(),
                            runtime.callAttr("shared_resources_json").toString());
                    appendLog(shared ? "게임 공용 리소스 저장소 연결을 준비했습니다."
                            : "공용 리소스 연결을 준비하지 못했습니다. 기존 게임 다운로드 경로를 사용합니다.");
                    if (!stopQueued.get())
                        UnifiedMP4Export.prepare(getApplicationContext(), runtime.callAttr("mp4_configuration_json").toString());
                    if (stopQueued.get()) UnifiedMP4Export.serverStopped();
                }
                JSONObject details = new JSONObject(runtime.callAttr("status_json").toString());
                if (UnifiedRuntime.isEnabled(this)) details.put("native_shared_resources", UnifiedSharedResources.snapshot());
                runtimeDetails = details.toString();
                if (!details.optBoolean("running", false)) {
                    throw new IllegalStateException("Runtime did not start");
                }
                runtimeDetailsReceivedAt = SystemClock.elapsedRealtime();
                if (!stopQueued.get()) {
                    state(R.string.status_running, true, false);
                    appendLog("게임 연결 127.0.0.1:50051 · 파일 전송 127.0.0.1:8080");
                    MAIN.postDelayed(pollState, 1500);
                }
            } catch (Throwable error) {
                Log.e("IdolyLocalServer", "Embedded server startup failed", error);
                appendLog("서버 시작 실패 (" + error.getClass().getSimpleName() + "). 앱 데이터와 포함된 서버 파일을 확인해 주세요.");
                state(R.string.status_failed, false, false);
                queueStop(true, true);
            }
        });
        return START_NOT_STICKY;
    }

    // ---- A server that nobody uses stops by itself, and comes back with the game. ----
    private final AutoStop autoStop = new AutoStop(SystemClock.elapsedRealtime());
    private static boolean sleeping, watching; // Main thread only.

    /** Wakes a server that had stopped by itself as soon as a screen of this app opens. */
    private static void watch(Context context) {
        if (watching || !(context.getApplicationContext() instanceof android.app.Application)) return;
        watching = true;
        ((android.app.Application) context.getApplicationContext()).registerActivityLifecycleCallbacks(new android.app.Application.ActivityLifecycleCallbacks() {
            @Override public void onActivityStarted(android.app.Activity activity) { if (sleeping) { sleeping = false; wake(activity, 40); } }
            @Override public void onActivityStopped(android.app.Activity activity) {}
            @Override public void onActivityCreated(android.app.Activity activity, android.os.Bundle saved) {}
            @Override public void onActivityResumed(android.app.Activity activity) {}
            @Override public void onActivityPaused(android.app.Activity activity) {}
            @Override public void onActivitySaveInstanceState(android.app.Activity activity, android.os.Bundle state) {}
            @Override public void onActivityDestroyed(android.app.Activity activity) {}
        });
    }

    /** A service that is still cleaning up cannot start again, so this waits for it to go. */
    private static void wake(android.app.Activity activity, int tries) {
        if (activeService != null) {
            if (tries > 0) MAIN.postDelayed(() -> wake(activity, tries - 1), 250);
            return;
        }
        try { activity.startForegroundService(new Intent(activity, ServerService.class).setAction(ACTION_START)); }
        catch (RuntimeException refused) { // The screen was left again in the meantime.
            sleeping = true; Log.w("IdolyLocalServer", "The server could not come back: " + refused.getClass().getSimpleName());
        }
    }

    /** Whether the app is in front, or still has work that needs the server. */
    private static boolean used(JSONObject details) {
        android.app.ActivityManager.RunningAppProcessInfo process = new android.app.ActivityManager.RunningAppProcessInfo();
        android.app.ActivityManager.getMyMemoryState(process);
        JSONObject library = details.optJSONObject("resource_library"), job = library == null ? null : library.optJSONObject("job");
        String state = job == null ? "" : job.optString("state");
        return process.importance <= android.app.ActivityManager.RunningAppProcessInfo.IMPORTANCE_FOREGROUND
                || UnifiedMP4Export.busy() || UnifiedMP4Export.saveInProgress() || ResourceTransfers.busy()
                || ACCOUNT_BUSY.get() || OFFICIAL_BUSY.get() || EVENTS_BUSY.get() || EXPORT_BUSY.get()
                || "preparing".equals(state) || "running".equals(state) || "export_ready".equals(state);
    }

    private void stopWhenUnused(JSONObject details) {
        int minutes = getSharedPreferences(MainActivity.SERVER_PREFS, MODE_PRIVATE).getInt(AutoStop.MINUTES, 0);
        JSONObject use = details.optJSONObject("use");
        // In the unified app the game asks by itself as long as its process lives, so there only its real requests count.
        long total = use == null ? 0 : use.optLong("requests", 0) + (UnifiedRuntime.isEnabled(this) ? 0 : use.optLong("polls", 0));
        if (!autoStop.due(minutes, SystemClock.elapsedRealtime(), used(details), total) || stopQueued.get()) return;
        appendLog("쓰지 않은 지 " + minutes + "분이 지나 서버를 중지합니다. 게임으로 돌아가면 다시 시작합니다.");
        MAIN.post(() -> { if (!stopQueued.get()) { sleeping = UnifiedRuntime.isEnabled(this); queueStop(true); } });
    }

    private void queueStop(boolean finishService) { queueStop(finishService, false); }

    private void queueStop(boolean finishService, boolean keepFailure) {
        if (!stopQueued.compareAndSet(false, true)) return;
        UnifiedMP4Export.serverStopped();
        ResourceTransfers.cancelLocal();
        MAIN.removeCallbacks(pollState);
        if (!keepFailure) state(R.string.status_stopping, running, true);
        try {
            worker.execute(() -> {
                try {
                    if (runtime != null) {
                        lastDiagnostics = captureDiagnostics();
                        runtime.callAttr("stop");
                        runtimeDetails = runtime.callAttr("status_json").toString();
                        lastDiagnostics = captureDiagnostics();
                    }
                } catch (Throwable error) {
                    appendLog("서버 정리 중 오류 (" + error.getClass().getSimpleName() + ").");
                } finally {
                    if (!keepFailure) {
                        appendLog("서버를 중지했습니다.");
                        state(R.string.status_stopped, false, false);
                    }
                    MAIN.post(() -> {
                        stopForeground(STOP_FOREGROUND_REMOVE);
                        if (finishService) stopSelf();
                    });
                }
            });
        } catch (RejectedExecutionException ignored) {
            // The serialized cleanup was already queued by onDestroy.
        }
    }

    @Override public void onDestroy() {
        destroyed = true;
        MAIN.removeCallbacks(pollState);
        if (activeService == this) activeService = null;
        queueStop(false);
        worker.shutdown();
        super.onDestroy();
    }

    /** Poll only on the same worker that owns Python lifecycle calls. */
    private void queuePoll() {
        if (destroyed || stopQueued.get() || !running || !pollQueued.compareAndSet(false, true)) return;
        try {
            worker.execute(() -> {
                try {
                    if (runtime != null && !stopQueued.get()) {
                        String value = runtime.callAttr("status_json").toString();
                        JSONObject details = new JSONObject(value);
                        if (!(details.opt("running") instanceof Boolean)) {
                            throw new IllegalArgumentException("Invalid runtime status");
                        }
                        if (UnifiedRuntime.isEnabled(this)) {
                            details.put("native_shared_resources", UnifiedSharedResources.snapshot());
                            value = details.toString();
                        }
                        runtimeDetailsReceivedAt = SystemClock.elapsedRealtime();
                        stopWhenUnused(details);
                        if (!value.equals(runtimeDetails)) {
                            runtimeDetails = value;
                            dispatch();
                        }
                    }
                } catch (Throwable error) {
                    // Keep the server running when only a display refresh fails.
                    Log.w("IdolyLocalServer", "Diagnostic status refresh failed: " + error.getClass().getSimpleName());
                } finally {
                    pollQueued.set(false);
                    if (!destroyed && !stopQueued.get() && running) MAIN.postDelayed(pollState, 1500);
                }
            });
        } catch (RejectedExecutionException ignored) {
            pollQueued.set(false);
        }
    }

    private String captureDiagnostics() {
        try {
            if (runtime != null) return runtime.callAttr("diagnostics_json").toString();
        } catch (Throwable error) {
            Log.w("IdolyLocalServer", "Diagnostic snapshot unavailable: " + error.getClass().getSimpleName());
        }
        return lastDiagnostics;
    }

    public static boolean isExporting() { return EXPORT_BUSY.get(); }

    /** User-picked document only; capture Python on the service worker, write off it. */
    public static void exportDiagnostics(Context context, Uri destination) {
        Context application = context.getApplicationContext();
        if (Looper.myLooper() != Looper.getMainLooper()) {
            MAIN.post(() -> exportDiagnostics(application, destination));
            return;
        }
        if (!EXPORT_BUSY.compareAndSet(false, true)) return;
        final String mp4 = UnifiedRuntime.isEnabled(application) ? UnifiedMP4Export.diagnostics().toString() : null;
        dispatch();
        ServerService service = activeService;
        if (service != null && !service.destroyed) {
            try {
                service.worker.execute(() -> {
                    lastDiagnostics = service.captureDiagnostics();
                    writeExport(application, destination, lastDiagnostics, mp4);
                });
                return;
            } catch (RejectedExecutionException ignored) {
                // The stopped service's last safe snapshot remains available.
            }
        }
        writeExport(application, destination, lastDiagnostics, mp4);
    }

    /** Export only the displayed immutable snapshot using the existing document worker. */
    public static void exportServerLogs(Context context, Uri destination, String snapshot) {
        Context application = context.getApplicationContext();
        if (destination == null || snapshot == null) {
            MAIN.post(() -> Toast.makeText(application, R.string.server_logs_export_failed, Toast.LENGTH_LONG).show());
            return;
        }
        if (!EXPORT_BUSY.compareAndSet(false, true)) return;
        dispatch();
        EXPORT_IO.execute(() -> {
            boolean success = false;
            try {
                try (OutputStream stream = application.getContentResolver().openOutputStream(destination, "wt")) {
                    if (stream == null) throw new IOException("Document is unavailable");
                    stream.write(snapshot.getBytes(StandardCharsets.UTF_8));
                }
                success = true;
            } catch (Exception error) {
                Log.w("IdolyLocalServer", "Server record export failed: " + error.getClass().getSimpleName());
            } finally {
                EXPORT_BUSY.set(false);
                boolean saved = success;
                MAIN.post(() -> Toast.makeText(application, saved ? R.string.server_logs_export_saved
                        : R.string.server_logs_export_failed, Toast.LENGTH_LONG).show());
                dispatch();
            }
        });
    }


    /** Fresh persisted observations are also exported after a full app process restart. */
    private static JSONObject readServerSettings(Context context) {
        try {
            PyObject module;
            synchronized (PYTHON_LOCK) {
                if (!Python.isStarted()) Python.start(new AndroidPlatform(context.getApplicationContext()));
                module = Python.getInstance().getModule("android_server_runtime");
            }
            String raw = module.callAttr("management_command_json",
                    context.getFilesDir().getAbsolutePath(), "server_settings_status", "{}").toString();
            if (raw.length() > 2 * 1024 * 1024) throw new IOException("Settings observations unavailable");
            JSONObject response = new JSONObject(raw);
            JSONObject settings = response.optJSONObject("settings");
            if (response.optBoolean("ok", false) && settings != null) return settings;
        } catch (Exception error) {
            Log.w("IdolyLocalServer", "Persisted diagnostics unavailable: " + error.getClass().getSimpleName());
        }
        JSONObject missing = new JSONObject();
        try { missing.put("available", false).put("error", "server_settings_unavailable"); }
        catch (org.json.JSONException impossible) { throw new IllegalStateException(impossible); }
        return missing;
    }

    private static void writeExport(Context context, Uri destination, String snapshot, String mp4) {
        final String details = runtimeDetails;
        final List<String> lines;
        synchronized (LOGS) { lines = new ArrayList<>(LOGS); }
        EXPORT_IO.execute(() -> {
            boolean success = false;
            try {
                JSONObject document = new JSONObject();
                document.put("schema", 1);
                document.put("server_version", BuildConfig.VERSION_NAME);
                document.put("server_version_code", BuildConfig.VERSION_CODE);
                document.put("bundled_data_sha256", BuildConfig.SERVER_DATA_SHA256);
                document.put("runtime", new JSONObject(details));
                document.put("diagnostics", new JSONObject(snapshot));
                document.put("server_logs", new JSONArray(lines));
                document.put("server_settings", readServerSettings(context));
                document.put("previous_process_exits", PreviousProcessExits.collect(context));
                if (mp4 != null) document.put("mp4_export", new JSONObject(mp4));
                if (UnifiedRuntime.isEnabled(context)) document.put("native_shared_resources", UnifiedSharedResources.snapshot());
                byte[] encoded = document.toString(2).getBytes(StandardCharsets.UTF_8);
                try (OutputStream stream = context.getContentResolver().openOutputStream(destination, "wt")) {
                    if (stream == null) throw new java.io.IOException("Document is unavailable");
                    stream.write(encoded);
                }
                success = true;
            } catch (Exception error) {
                Log.w("IdolyLocalServer", "Diagnostic export failed: " + error.getClass().getSimpleName());
            } finally {
                EXPORT_BUSY.set(false);
                boolean saved = success;
                MAIN.post(() -> Toast.makeText(context, saved ? R.string.export_saved : R.string.export_failed,
                                               Toast.LENGTH_LONG).show());
                dispatch();
            }
        });
    }

    @Override public IBinder onBind(Intent intent) { return null; }
}
