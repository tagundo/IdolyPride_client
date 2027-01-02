package game.qualiarts.idolypride.localserver;

import android.content.Context;
import android.os.Handler;
import android.os.Looper;

import com.chaquo.python.PyObject;

import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;

import java.io.File;
import java.util.List;

/** Joins finished videos into one. The work is done by idoly_local.mp4_join, which the iOS app uses as well. */
final class VideoJoin {
    interface Answer { void ready(JSONObject value); }
    private static final Handler MAIN = new Handler(Looper.getMainLooper());
    private static volatile JSONObject state = new JSONObject();

    /** {"phase": "joining", "done", "failed" or "cancelled", "share", "error"}; empty before the first one. */
    static JSONObject state() { return state; }
    static boolean busy() { return state.optString("phase").equals("joining"); }

    private static JSONObject ask(Context context, JSONObject request) throws Exception {
        PyObject module = ServerService.pythonModule(context.getApplicationContext(), "idoly_local.mp4_join");
        return new JSONObject(module.callAttr("command", request.toString()).toString());
    }
    private static JSONObject failure(String code) {
        try { return new JSONObject().put("phase", "failed").put("error", code).put("ok", false); }
        catch (JSONException impossible) { return new JSONObject(); }
    }
    private static JSONArray paths(List<UnifiedMP4Export.SaveTarget> parts) {
        JSONArray result = new JSONArray();
        for (UnifiedMP4Export.SaveTarget part : parts) result.put(new File(part.root, part.outputId + ".mp4").getPath());
        return result;
    }

    /** Whether the videos fit together: {"ok", "same", "error"}. Answers on the main thread. */
    static void look(Context context, List<UnifiedMP4Export.SaveTarget> parts, Answer answer) {
        new Thread(() -> {
            JSONObject value;
            try { value = ask(context, new JSONObject().put("do", "look").put("paths", paths(parts))); }
            catch (Exception | LinkageError unavailable) { value = failure("mp4_join_failed"); }
            JSONObject shown = value; MAIN.post(() -> answer.ready(shown));
        }, "IdolyMp4JoinLook").start();
    }

    static synchronized void start(Context context, List<UnifiedMP4Export.SaveTarget> parts) {
        if (busy()) return;
        Context application = context.getApplicationContext();
        UnifiedMP4Export.JoinedOutput output = UnifiedMP4Export.newJoinedOutput(application, parts);
        if (output == null) { state = failure("mp4_join_failed"); return; }
        try { state = new JSONObject().put("phase", "joining").put("share", 0); } catch (JSONException impossible) { return; }
        new Thread(() -> {
            JSONObject now;
            try {
                now = ask(application, new JSONObject().put("do", "start").put("id", output.target.outputId).put("paths", paths(parts))
                        .put("target", new File(output.target.root, output.target.outputId + ".mp4").getPath()));
                while (now.optString("phase").equals("joining")) {
                    state = now; Thread.sleep(300);
                    now = ask(application, new JSONObject().put("do", "status"));
                }
            } catch (Exception | LinkageError unavailable) { now = failure("mp4_join_failed"); }
            JSONObject ended = now;
            MAIN.post(() -> {
                if (ended.optString("phase").equals("done")) UnifiedMP4Export.joinedOutputReady(output);
                state = ended;
            });
        }, "IdolyMp4Join").start();
    }

    static void cancel(Context context) {
        new Thread(() -> {
            try { ask(context, new JSONObject().put("do", "cancel")); }
            catch (Exception | LinkageError unavailable) { /* It ends by itself. */ }
        }, "IdolyMp4JoinCancel").start();
    }

    private VideoJoin() { }
}
