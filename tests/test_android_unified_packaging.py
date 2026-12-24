from __future__ import annotations

import copy
import hashlib
import io
import json
import xml.etree.ElementTree as ET
from zipfile import ZipFile, ZipInfo, ZIP_DEFLATED
import struct
from pathlib import Path
import shutil
import subprocess

import pytest

from tools import package_android_unified as unified


A = unified.ANDROID


def manifest():
    return f'''<manifest xmlns:android="{A[1:-1]}" package="{unified.PACKAGE}"
        android:versionCode="414" android:versionName="6.1.1">
        <uses-sdk android:minSdkVersion="28" android:targetSdkVersion="36"/>
        <application android:icon="@mipmap/app_icon" android:networkSecurityConfig="@xml/network_security_config"
            android:appComponentFactory="androidx.core.app.CoreComponentFactory" android:resizeableActivity="false">
          <meta-data android:name="android.max_aspect" android:value="2.33334"/>
          <activity android:name="{unified.ORIGINAL_ACTIVITY}" android:theme="@style/UnityThemeSelector"
              android:exported="true" android:launchMode="singleTask" android:screenOrientation="fullUser"
              android:configChanges="orientation|screenSize" android:maxAspectRatio="2.33334" android:resizeableActivity="false">
            <intent-filter><action android:name="android.intent.action.MAIN"/>
              <category android:name="android.intent.category.LAUNCHER"/></intent-filter>
            <intent-filter><action android:name="android.intent.action.VIEW"/>
              <category android:name="android.intent.category.BROWSABLE"/>
              <data android:scheme="{unified.PACKAGE}" android:host="stat.game-idolypride.jp" android:pathPrefix="/app"/>
            </intent-filter><meta-data android:name="unityplayer.UnityActivity" android:value="true"/>
          </activity>
          <provider android:name="sdk.SomeProvider" android:authorities="{unified.PACKAGE}.sdk" android:exported="false"/>
          <meta-data android:name="custom_notification_android_activity" android:value="{unified.ORIGINAL_ACTIVITY}"/>
        </application></manifest>'''.encode()


def test_only_server_is_launcher_and_unity_alias_keeps_deep_links():
    before = ET.fromstring(manifest())
    after = ET.fromstring(unified.transform_manifest(manifest()))
    app = after.find("application")
    assert after.find("uses-sdk").attrib == {A + "minSdkVersion": "30", A + "targetSdkVersion": "36"}
    assert app.get(A + "networkSecurityConfig") == before.find("application").get(A + "networkSecurityConfig")
    providers = app.findall("provider")
    assert [n.attrib for n in providers] == [n.attrib for n in before.find("application").findall("provider")]
    activities = {n.get(A + "name"): n for n in app.findall("activity")}
    game = activities[unified.GAME_ACTIVITY]
    original = before.find("application/activity")
    for name, value in original.attrib.items():
        if name not in (A + "name", A + "exported", A + "resizeableActivity", A + "configChanges", A + "maxAspectRatio"):
            assert game.get(name) == value
    assert game.get(A + "resizeableActivity") == app.get(A + "resizeableActivity") == "true"
    assert not game.get(A + "maxAspectRatio")
    assert set(original.get(A + "configChanges").split("|")) <= set(game.get(A + "configChanges").split("|"))
    assert set(unified.WINDOW_CONFIG_CHANGES) <= set(game.get(A + "configChanges").split("|"))
    assert not any(n.get(A + "name") == "android.max_aspect" for n in app.findall("meta-data"))
    assert game.find("meta-data").attrib == original.find("meta-data").attrib
    assert not game.findall("intent-filter")
    alias = app.find("activity-alias")
    assert list(app).index(activities[unified.MENU_ACTIVITY]) < list(app).index(alias)
    assert alias.get(A + "name") == unified.ORIGINAL_ACTIVITY
    assert alias.get(A + "targetActivity") == unified.MENU_ACTIVITY
    assert alias.find("intent-filter/data").attrib == original.findall("intent-filter")[1].find("data").attrib
    launchers = [n.get(A + "name") for n in app for f in n.findall("intent-filter")
                 if any(c.get(A + "name") == "android.intent.category.LAUNCHER" for c in f.findall("category"))]
    assert launchers == [unified.MENU_ACTIVITY]
    assert app.get(A + "extractNativeLibs") == "true"
    assert app.get(A + "appComponentFactory") == unified.COMPONENT_FACTORY
    assert not app.get(A + "name")


def test_fold_resize_preserves_all_unity_handlers_and_unrelated_sdk_policy():
    before = ET.fromstring(manifest())
    app = before.find("application")
    original = app.find("activity")
    original_changes = ("mcc|mnc|locale|touchscreen|keyboard|keyboardHidden|navigation|orientation|"
                        "screenLayout|uiMode|screenSize|smallestScreenSize|density|layoutDirection|fontScale|colorMode")
    original.set(A + "configChanges", original_changes)
    original.set(A + "minAspectRatio", "1.4")
    app.set(A + "maxAspectRatio", "2.33334")
    sdk = ET.SubElement(app, "activity", {A + "name": "sdk.ExternalActivity", A + "resizeableActivity": "false",
                                        A + "configChanges": "orientation|screenSize", A + "screenOrientation": "portrait"})
    after = ET.fromstring(unified.transform_manifest(ET.tostring(before))).find("application")
    game = next(n for n in after.findall("activity") if n.get(A + "name") == unified.GAME_ACTIVITY)
    menu = next(n for n in after.findall("activity") if n.get(A + "name") == unified.MENU_ACTIVITY)
    assert game.get(A + "configChanges") == original_changes
    assert game.get(A + "screenOrientation") == "fullUser"
    assert not game.get(A + "minAspectRatio") and not after.get(A + "maxAspectRatio")
    assert menu.get(A + "resizeableActivity") == "true"
    # Native menu recreation recalculates its columns and restores state; the
    # original Unity instance receives its configuration through its superclass.
    assert menu.get(A + "configChanges") is None
    assert next(n for n in after.findall("activity") if n.get(A + "name") == "sdk.ExternalActivity").attrib == sdk.attrib


@pytest.mark.parametrize("mutation", [
    lambda t: t.set("package", "official.package"),
    lambda t: t.set(A + "versionCode", "415"),
    lambda t: t.find("uses-sdk").set(A + "minSdkVersion", "29"),
    lambda t: t.find("application").set(A + "name", "sdk.SomeApplication"),
    lambda t: t.find("application").set(A + "appComponentFactory", "sdk.OtherFactory"),
    lambda t: t.find("application/provider").set(A + "process", ":other"),
    lambda t: t.find("application").append(copy.deepcopy(t.find("application/activity"))),
])
def test_manifest_source_drift_rejected(mutation):
    tree = ET.fromstring(manifest())
    mutation(tree)
    with pytest.raises(ValueError):
        unified.transform_manifest(ET.tostring(tree))


@pytest.mark.parametrize("names", [
    ["../escape"], ["/absolute"], ["a\\b"], ["a/./b"], ["a", "A"], ["a", "a"],
])
@pytest.mark.filterwarnings("ignore:Duplicate name:UserWarning")
def test_unsafe_inventory_rejected(names):
    buffer = io.BytesIO()
    with ZipFile(buffer, "w") as archive:
        for name in names:
            archive.writestr(name, b"x")
    with ZipFile(buffer) as archive, pytest.raises(ValueError):
        unified.inventory(archive)


def test_inventory_rejects_symlink():
    buffer = io.BytesIO()
    with ZipFile(buffer, "w") as archive:
        info = ZipInfo("assets/file")
        info.external_attr = 0o120777 << 16
        archive.writestr(info, "target")
    with ZipFile(buffer) as archive, pytest.raises(ValueError):
        unified.inventory(archive)


def test_merge_rejects_namespace_collision_and_missing_marker():
    additions = {unified.MARKER, unified.RESOURCES_ASSET, unified.LIVE_ENGINE, "classes7.dex"}
    unified.validate_merge({"classes.dex", "resources.arsc"}, {"assets/chaquopy/app.imy"}, additions)
    for host, extra in [({"resources.arsc"}, additions), ({"classes7.dex"}, additions),
                        ({"assets/a"}, additions - {unified.MARKER}), ({"assets/a"}, additions - {unified.LIVE_ENGINE}),
                        ({unified.LIVE_ENGINE}, additions)]:
        with pytest.raises(ValueError):
            unified.validate_merge({"classes.dex", "resources.arsc"}, host, extra)


ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def engine(tmp_path):
    """A build result of this checkout around a minimal ELF; no real library is needed."""
    builder = unified.live_engine_builder(ROOT)
    source = json.loads((ROOT / "native-live-engine/source-manifest.json").read_text())
    image = bytearray(120)
    image[:6] = b"\x7fELF\x02\x01"
    struct.pack_into("<HHI", image, 16, 3, 183, 1)
    struct.pack_into("<Q", image, 32, 64)
    struct.pack_into("<HH", image, 54, 56, 1)
    struct.pack_into("<IIQQQQQQ", image, 64, 1, 5, 0, 0, 0, len(image), len(image), 16384)
    folder = tmp_path / "engine"
    folder.mkdir()

    def write(library=bytes(image) + b"".join(name.encode() + b"\0" for name in builder.C_ABI), **values):
        (folder / "libidoly_live.so").write_bytes(library)
        (folder / "build-report.json").write_text(json.dumps({
            "target": "android", "android_abi": "arm64-v8a", "abi_version": 1,
            "ruleset": source["ruleset"], "upstream_commit": source["upstream_commit"],
            "library_bytes": len(library), "library_sha256": hashlib.sha256(library).hexdigest(),
            "build_inputs": builder.build_inputs(), "dependencies": ["fmt"], **values}))
        return folder, library
    return write


def test_the_live_engine_and_its_notices_come_from_a_build_of_this_source(engine):
    folder, library = engine()
    members, receipt = unified.validate_live_engine(folder, ROOT)
    assert members[unified.LIVE_ENGINE] == library and "dependencies" not in receipt
    assert receipt["library_sha256"] == hashlib.sha256(library).hexdigest()
    assert members["assets/native-live-engine/NOTICE"] == (ROOT / "native-live-engine/NOTICE").read_bytes()
    assert len(members) == 8 and "assets/native-live-engine/source-manifest.json" in members


@pytest.mark.parametrize("values", [
    {"target": "linux"}, {"android_abi": "x86_64"}, {"abi_version": 2}, {"ruleset": "live-v4"},
    {"upstream_commit": "0" * 40}, {"library_bytes": 1}, {"library_sha256": "0" * 64}, {"build_inputs": None},
    # A build of an older checkout, and a report written before builds named their inputs.
    {"build_inputs": {"source-manifest.json": "0" * 64}}, {"library": b"not an ELF image"},
])
def test_a_live_engine_of_another_source_or_target_is_refused(engine, values):
    folder, _ = engine(**values)
    with pytest.raises(ValueError):
        unified.validate_live_engine(folder, ROOT)


def test_a_live_engine_without_the_c_abi_is_refused(engine):
    _, library = engine()
    folder, _ = engine(library.replace(b"IdolyLiveSimulate", b"IdolyLiveSomething"))
    with pytest.raises(ValueError, match="C ABI"):
        unified.validate_live_engine(folder, ROOT)


def test_packaging_never_keeps_the_live_engine_of_the_server_apk(tmp_path, engine):
    client, server, languages = (tmp_path / name for name in ("client.apk", "server.apk", "languages.zip"))
    resources, donor = tmp_path / "resources.apk", b"engine of an older server"
    resources.write_bytes(b"resources")
    notices = {unified.LIVE_NOTICES + "NOTICE": b"old notice", unified.LIVE_NOTICES + "OLD": b"old"}
    for path, members in ((client, {"AndroidManifest.xml": b"old", "classes.dex": b"game"}), (languages, {"assets/l": b"l"}),
                          (server, {**dict.fromkeys(unified.SERVER_ASSETS, b"data"), unified.pybundle.APP: b"old",
                                    unified.pybundle.BUILD: b"old", unified.LIVE_ENGINE: donor, **notices,
                                    "lib/arm64-v8a/libpython.so": b"python"})):
        with ZipFile(path, "x", compression=ZIP_DEFLATED) as archive:
            for name, raw in members.items():
                archive.writestr(name, raw)
    current, _ = unified.validate_live_engine(engine()[0], ROOT)

    def merge(name, live_engine):
        target = tmp_path / name
        before, _marker = unified.merge_apk(client, server, target, b"manifest", "classes2.dex", b"dex", resources,
                                            b"app", b"build", languages, {}, live_engine)
        return target, before
    with pytest.raises(ValueError, match="live engine built from this source"):
        merge("refused.apk", {})
    target, before = merge("merged.apk", current)
    with ZipFile(target) as archive:
        assert {name: archive.read(name) for name in current} == current
        assert unified.LIVE_NOTICES + "OLD" not in archive.namelist() and donor not in target.read_bytes()
        assert archive.read("lib/arm64-v8a/libpython.so") == b"python"
    # The final package is read back as well, whatever wrote it.
    with pytest.raises(ValueError, match="live engine differs"):
        unified.verify_preservation(target, before, "classes2.dex", set(), {**current, unified.LIVE_ENGINE: donor})


def test_every_workflow_of_the_current_packager_builds_the_live_engine():
    packaging = {path.name: path.read_text() for path in (ROOT / ".github/workflows").glob("*.yml")
                 if "tools/package_android_unified.py --prototype" in path.read_text()}
    # This one packages a frozen commit, whose server and packager belong to the old engine.
    frozen = packaging.pop("build-shared-resource-preview.yml")
    assert "ref: 1d583f4e1af17b92048cf01f5cc1781fe1905729" in frozen and "--live-engine" not in frozen
    assert len(packaging) == 4
    for name, text in packaging.items():
        steps = text.index("go-version: '1.27.3'"), text.index("native-live-engine/scripts/build.py --target android"), \
            text.index("package_android_unified.py --prototype"), text.index("--live-engine")
        assert steps == tuple(sorted(steps)), name


def test_only_signature_material_is_removed():
    assert unified.signature_member("META-INF/CERT.RSA")
    assert unified.signature_member("META-INF/MANIFEST.MF")
    assert not unified.signature_member("META-INF/licenses/NOTICE")
    assert not unified.signature_member("META-INF/services/a.Service")


def test_dex_indexing_and_malformed_dex():
    assert unified.next_dex_name(["classes.dex", "classes2.dex", "res/a"]) == "classes3.dex"
    for names in [[], ["classes2.dex"], ["classes.dex", "classes3.dex"]]:
        with pytest.raises(ValueError):
            unified.next_dex_name(names)
    for raw in (b"", b"dex\n038\0" + bytes(200), bytes(32 * unified.MIB + 1)):
        with pytest.raises(ValueError):
            unified.dex_classes(raw)


def test_build_config_includes_all_integrity_fields():
    text = unified.build_config(unified.SERVER_ASSETS).decode()
    assert f'APPLICATION_ID = "{unified.PACKAGE}"' in text
    for name in ("SERVER_DATA", "BUNDLED_TRANSLATIONS", "STARTUP_TRANSLATIONS"):
        assert name + "_SHA256" in text
        assert name + "_BYTES" in text


def test_raw_writer_preserves_original_compressed_spans(tmp_path):
    original, merged = tmp_path / "input.zip", tmp_path / "output.zip"
    content = b"Unity data with deliberately nondefault deflate parameters\n" * 4096
    with ZipFile(original, "x", compression=ZIP_DEFLATED, compresslevel=1) as archive:
        archive.writestr("assets/bin/Data/level0", content)
    with ZipFile(original) as archive, unified.RawZipWriter(merged) as writer:
        info = archive.getinfo("assets/bin/Data/level0")
        archive.fp.seek(info.header_offset + 26)
        nlen, extra = struct.unpack("<HH", archive.fp.read(4))
        archive.fp.seek(info.header_offset + 30 + nlen + extra)
        encoded_before = archive.fp.read(info.compress_size)
        writer.bytes("prefix", b"new member changes the offsets")
        writer.raw(archive, info)
    with ZipFile(merged) as archive:
        assert archive.read(info.filename) == content
        after = archive.getinfo(info.filename)
        archive.fp.seek(after.header_offset + 26)
        nlen, extra = struct.unpack("<HH", archive.fp.read(4))
        archive.fp.seek(after.header_offset + 30 + nlen + extra)
        assert archive.fp.read(after.compress_size) == encoded_before


def test_raw_writer_aligns_native_members_to_16k(tmp_path):
    target = tmp_path / "native.apk"
    with unified.RawZipWriter(target) as writer:
        writer.bytes("prefix", b"moves the native entry")
        writer.bytes("lib/arm64-v8a/libtest.so", b"ELF fixture")
    with ZipFile(target) as archive:
        info = archive.getinfo("lib/arm64-v8a/libtest.so")
        archive.fp.seek(info.header_offset + 26)
        name, extra = struct.unpack("<HH", archive.fp.read(4))
        assert (info.header_offset + 30 + name + extra) % 16384 == 0
        assert archive.read(info.filename) == b"ELF fixture"


def test_component_factory_cold_restore_uses_plain_activity_and_calls_base_super(tmp_path):
    javac, java = shutil.which("javac"), shutil.which("java")
    if not javac or not java:
        pytest.skip("JDK required for actual component-factory fixture")
    sources = {
        "android/os/Bundle.java": "package android.os; public class Bundle {}",
        "android/util/Log.java": '''package android.util; public class Log {
          public static final java.util.List<String> rows=new java.util.ArrayList<>();
          public static int i(String tag,String value){rows.add(tag+":"+value);return 0;}
        }''',
        "android/app/Activity.java": '''package android.app; public class Activity {
          public int supers, finishes; public android.content.Intent incoming, started;
          public android.os.Bundle restored;
          protected void onCreate(android.os.Bundle b) { supers++; restored=b; }
          public android.content.Intent getIntent() { return incoming; }
          public void startActivity(android.content.Intent i) { started=i; }
          public void finish() { finishes++; }
        }''',
        "android/content/Intent.java": '''package android.content; public class Intent {
          public static final String ACTION_MAIN="main";
          public static final int FLAG_ACTIVITY_CLEAR_TOP=1, FLAG_ACTIVITY_SINGLE_TOP=2;
          public String action, language, payload; public Class<?> target; public int flags;
          public Intent(String a) { action=a; }
          public Intent setClass(android.app.Activity a,Class<?> c) { target=c;return this; }
          public Intent addFlags(int f) { flags|=f;return this; }
          public void removeExtra(String name) { language=null; }
        }''',
        "androidx/core/app/CoreComponentFactory.java": '''package androidx.core.app;
          public class CoreComponentFactory { public int calls;
            public android.app.Activity instantiateActivity(ClassLoader l,String n,android.content.Intent i)
              throws InstantiationException,IllegalAccessException,ClassNotFoundException {
                calls++; return (android.app.Activity)l.loadClass(n).newInstance();
            }
          }''',
    }
    package = "game/qualiarts/idolypride/localserver/"
    sources[package + "UnifiedRuntime.java"] = '''package game.qualiarts.idolypride.localserver;
      import android.content.Intent; final class UnifiedRuntime {
        static final String GAME="game.qualiarts.idolypride.localserver.FakeGameActivity",EXPECTED_LANGUAGE="language";
        static String expectedLanguage(Intent i) { return i==null?null:i.language; }
        static void copyLaunchPayload(Intent to,Intent from) { to.action=from.action;to.payload=from.payload; }
      }'''
    sources[package + "UnifiedGameAssets.java"] = '''package game.qualiarts.idolypride.localserver;
      final class UnifiedGameAssets { static ReadySnapshot ready;
        static final class ReadySnapshot { final String language; ReadySnapshot(String l) {language=l;} }
        static ReadySnapshot readySnapshot() { return ready; }
      }'''
    sources[package + "ServerService.java"] = '''package game.qualiarts.idolypride.localserver;
      final class ServerService { static boolean running; static boolean resourceServerRunning(){return running;} }'''
    sources[package + "MainActivity.java"] = '''package game.qualiarts.idolypride.localserver;
      public class MainActivity extends android.app.Activity { static RuntimeException failure; public MainActivity(){if(failure!=null)throw failure;} }'''
    sources[package + "FakeGameActivity.java"] = '''package game.qualiarts.idolypride.localserver;
      public class FakeGameActivity extends android.app.Activity { static int constructed;
        public FakeGameActivity(){constructed++;} }'''
    sources[package + "FactoryFixture.java"] = '''package game.qualiarts.idolypride.localserver;
      import android.app.Activity; import android.content.Intent;
      public class FactoryFixture {
        static void need(boolean b) { if(!b)throw new AssertionError(); }
        public static void main(String[] args) throws Exception {
          UnifiedComponentFactory factory=new UnifiedComponentFactory();
          Intent incoming=new Intent("view");incoming.language="ko";incoming.payload="notification";
          ClassLoader loader=FactoryFixture.class.getClassLoader();
          Activity cold=factory.instantiateActivity(loader,UnifiedRuntime.GAME,incoming);
          need(cold instanceof UnifiedGameRecoveryActivity && FakeGameActivity.constructed==0);
          cold.incoming=incoming;((UnifiedGameRecoveryActivity)cold).onCreate(new android.os.Bundle());
          need(cold.supers==1 && cold.restored==null && cold.finishes==1 && cold.started.target==MainActivity.class);
          need("view".equals(cold.started.action) && "notification".equals(cold.started.payload));
          need(cold.started.language==null && cold.started.flags==3);
          UnifiedGameAssets.ready=new UnifiedGameAssets.ReadySnapshot("ko");
          need(factory.instantiateActivity(loader,UnifiedRuntime.GAME,incoming) instanceof UnifiedGameRecoveryActivity);
          ServerService.running=true;incoming.language="ja";
          need(factory.instantiateActivity(loader,UnifiedRuntime.GAME,incoming) instanceof UnifiedGameRecoveryActivity);
          incoming.language="ko";
          need(factory.instantiateActivity(loader,UnifiedRuntime.GAME,incoming) instanceof FakeGameActivity);
          need(FakeGameActivity.constructed==1);
          need(factory.instantiateActivity(loader,MainActivity.class.getName(),incoming) instanceof MainActivity);
          need(factory.calls==5);
          need(android.util.Log.rows.size()==2 && android.util.Log.rows.get(0).endsWith("launcher_constructor_begin")
              && android.util.Log.rows.get(1).endsWith("launcher_constructor_returned"));
          RuntimeException failure=new IllegalStateException("password=never-print-intent-or-message");
          MainActivity.failure=failure;
          try{factory.instantiateActivity(loader,MainActivity.class.getName(),incoming);throw new AssertionError();}
          catch(RuntimeException caught){need(caught==failure);}
          need(factory.calls==6 && android.util.Log.rows.get(3).endsWith("launcher_constructor_failed:java.lang.IllegalStateException"));
          for(String row:android.util.Log.rows)need(!row.contains("password")&&!row.contains("notification"));
        }
      }'''
    repo = Path(__file__).resolve().parents[1]
    for name in ("UnifiedComponentFactory", "UnifiedGameRecoveryActivity"):
        sources[package + name + ".java"] = (repo / unified.UNIFIED_JAVA_ROOT / package / (name + ".java")).read_text()
    paths = []
    for name, raw in sources.items():
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(raw)
        paths.append(path)
    classes = tmp_path / "classes"
    classes.mkdir()
    subprocess.run([javac, "-J-Xmx256m", "--release", "17", "-d", str(classes), *map(str, paths)],
                   capture_output=True, check=True, timeout=30)
    subprocess.run([java, "-Xmx128m", "-cp", str(classes), unified.SERVER_PACKAGE + ".FactoryFixture"],
                   capture_output=True, check=True, timeout=30)


def test_game_menu_hold_policy_and_original_touch_dispatch(tmp_path):
    javac, java = shutil.which("javac"), shutil.which("java")
    if not javac or not java:
        pytest.skip("JDK required for actual gesture fixture")
    sources = {
        "android/content/res/Configuration.java": "package android.content.res; public class Configuration {public int orientation,screenWidthDp,screenHeightDp,smallestScreenWidthDp,densityDpi;}",
        "android/view/Display.java": "package android.view; public class Display {public static final int INVALID_DISPLAY=-1;public int getDisplayId(){return 0;}}",
        "android/os/Bundle.java": "package android.os; public class Bundle {}",
        "android/util/Log.java": '''package android.util; public class Log {
          public static final java.util.List<String> rows=new java.util.ArrayList<>();
          public static int i(String tag,String value){rows.add(tag+":"+value);return 0;}
        }''',
        "android/os/Looper.java": "package android.os; public class Looper { public static Looper getMainLooper(){return null;} }",
        "android/os/SystemClock.java": "package android.os; public class SystemClock { public static long now; public static long uptimeMillis(){return now;} }",
        "android/os/Handler.java": '''package android.os; import java.util.*;
          public class Handler { public Handler(Looper l){} static class Job {Runnable r;long at;Job(Runnable r,long t){this.r=r;at=t;}}
            static final List<Job> jobs=new ArrayList<>();
            public void removeCallbacks(Runnable r){jobs.removeIf(j->j.r==r);}
            public void postDelayed(Runnable r,long delay){jobs.add(new Job(r,SystemClock.now+delay));}
            public static void advance(long now){SystemClock.now=now;
              for(;;){Job due=null;for(Job j:jobs)if(j.at<=now){due=j;break;}if(due==null)return;
                jobs.remove(due);due.r.run();}}
          }''',
        "android/util/DisplayMetrics.java": "package android.util; public class DisplayMetrics { public float density=1; }",
        "android/content/res/Resources.java": '''package android.content.res; public class Resources {
          public Configuration getConfiguration(){return new Configuration();}
          public android.util.DisplayMetrics getDisplayMetrics(){return new android.util.DisplayMetrics();} }''',
        "android/content/Context.java": "package android.content; public class Context {}",
        "android/content/Intent.java": '''package android.content; public class Intent {
          public static final int FLAG_ACTIVITY_CLEAR_TOP=1,FLAG_ACTIVITY_SINGLE_TOP=2,FLAG_ACTIVITY_REORDER_TO_FRONT=4;
          public int flags;public Class<?> target;public Intent(Context c,Class<?> t){target=t;}
          public Intent addFlags(int f){flags|=f;return this;} }''',
        "android/view/View.java": '''package android.view; public class View {
          public interface OnLayoutChangeListener { void onLayoutChange(View v,int l,int t,int r,int b,int ol,int ot,int or,int ob); }
          public void addOnLayoutChangeListener(OnLayoutChangeListener l){}public void removeOnLayoutChangeListener(OnLayoutChangeListener l){}
          public Display getDisplay(){return new Display();}
          public int getWidth(){return 1000;}public int getHeight(){return 800;} }''',
        "android/view/Window.java": "package android.view; public class Window { public View getDecorView(){return new View();} }",
        "android/view/ViewConfiguration.java": '''package android.view; public class ViewConfiguration {
          public static ViewConfiguration get(android.content.Context c){return new ViewConfiguration();}
          public int getScaledTouchSlop(){return 8;} }''',
        "android/view/MotionEvent.java": '''package android.view; public class MotionEvent {
          public static final int ACTION_DOWN=0,ACTION_UP=1,ACTION_MOVE=2,ACTION_CANCEL=3,ACTION_OUTSIDE=4,ACTION_POINTER_DOWN=5,ACTION_POINTER_UP=6;
          public static int obtained,recycled;int action,pointers;float x,y;long time;boolean dead;
          public MotionEvent(int a,int n,float x,float y,long t){action=a;pointers=n;this.x=x;this.y=y;time=t;}
          public int getActionMasked(){return action;}public int getPointerCount(){return pointers;}
          public float getX(){return x;}public float getY(){return y;}public long getEventTime(){return time;}
          public void setAction(int a){action=a;}public static MotionEvent obtain(MotionEvent e){obtained++;return new MotionEvent(e.action,e.pointers,e.x,e.y,e.time);}
          public void recycle(){if(dead)throw new AssertionError("double recycle");dead=true;recycled++;}
        }''',
        "android/app/Activity.java": '''package android.app; public class Activity extends android.content.Context {
          public int dispatches,lastAction,pauses,destroys,starts;public android.content.Intent started;
          public Runnable beforeStart;public boolean failStart;
          protected void onCreate(android.os.Bundle b){}protected void onPause(){pauses++;}protected void onDestroy(){destroys++;}
          protected void onResume(){}protected void onStart(){}protected void onStop(){}public boolean isInMultiWindowMode(){return false;}
          protected void onSaveInstanceState(android.os.Bundle b){}protected void onActivityResult(int r,int c,android.content.Intent i){}
          public int orientation=-1;public void setRequestedOrientation(int v){orientation=v;}
          public void onConfigurationChanged(android.content.res.Configuration c){}
          public void onMultiWindowModeChanged(boolean m,android.content.res.Configuration c){}
          public void onWindowFocusChanged(boolean focused){}
          public boolean dispatchTouchEvent(android.view.MotionEvent e){dispatches++;lastAction=e.getActionMasked();return false;}
          public String getPackageCodePath(){return "installed.apk";}public android.content.Intent getIntent(){return null;}
          public android.view.Window getWindow(){return new android.view.Window();}
          public android.content.res.Resources getResources(){return new android.content.res.Resources();}
          public boolean isFinishing(){return false;}public boolean isDestroyed(){return false;}
          public void startActivity(android.content.Intent i){if(beforeStart!=null)beforeStart.run();if(failStart)throw new RuntimeException("launch failed");started=i;starts++;}
        }''',
        "com/google/firebase/MessagingUnityPlayerActivity.java": '''package com.google.firebase;
          public class MessagingUnityPlayerActivity extends android.app.Activity {}''',
    }
    package = "game/qualiarts/idolypride/localserver/"
    sources[package + "UnifiedRuntime.java"] = '''package game.qualiarts.idolypride.localserver;
      final class UnifiedRuntime {static boolean isEnabled(android.content.Context c){return true;}
        static void installResources(android.content.Context c){}static String expectedLanguage(android.content.Intent i){return "ko";} }'''
    sources[package + "UnifiedGameAssets.java"] = '''package game.qualiarts.idolypride.localserver;
      final class UnifiedGameAssets {static String freeze(android.content.Context c,String l)throws java.io.IOException{return "data.zip";} }'''
    sources[package + "UnifiedWindowing.java"] = '''package game.qualiarts.idolypride.localserver;
      final class UnifiedWindowing {static void update(boolean mode){} }'''
    sources[package + "MainActivity.java"] = "package game.qualiarts.idolypride.localserver; public class MainActivity extends android.app.Activity { static RuntimeException failure; public MainActivity(){if(failure!=null)throw failure;} }"
    sources[package + "UnifiedMP4Export.java"] = '''package game.qualiarts.idolypride.localserver;
      final class UnifiedMP4Export {static boolean held;static boolean orientationRequested(android.app.Activity a,int v){return !held;}
        static void restoreState(android.content.Context c,android.os.Bundle b){}
        static void attachGame(android.app.Activity a){}static void geometrySource(String s,int a,int b,int c,int d){}static void geometryChanged(android.app.Activity a){}
        static boolean menuOpening;static int menuOpenFailures;
        static void serverMenuOpening(android.app.Activity a){menuOpening=true;}
        static void serverMenuOpenFailed(android.app.Activity a){menuOpening=false;menuOpenFailures++;}
        static void focusChanged(android.app.Activity a,boolean focused){}
        static void gamePaused(android.app.Activity a){}static void gameResumed(android.app.Activity a){}static void gameDestroyed(android.app.Activity a){}
        static void gameStarted(android.app.Activity a){}static void gameStopped(android.app.Activity a){}
        static void gameResuming(android.app.Activity a){}static void gamePauseCompleted(android.app.Activity a){}
        static void saveState(android.os.Bundle b){}static boolean activityResult(android.app.Activity a,int r,int c,android.content.Intent i){return false;} }'''
    sources[package + "GestureFixture.java"] = '''package game.qualiarts.idolypride.localserver;
      import android.os.Handler;import android.os.SystemClock;import android.view.MotionEvent;import android.content.Intent;
      public class GestureFixture {
        static void need(boolean b){if(!b)throw new AssertionError();}
        static MotionEvent event(int a,int n,float x,float y){return new MotionEvent(a,n,x,y,SystemClock.now);}
        public static void main(String[] args){
          UnifiedMenuGesture p=new UnifiedMenuGesture();
          p.down(1,700,10,1000,800,1,8,0);need(!p.pending());
          p.down(1,750,200,1000,800,1,8,100);need(p.pending());
          need(!p.claim(2099)&&p.remaining(2099)==1&&p.claim(2100)&&p.claimed());
          p.down(1,241,119,400,400,1,8,0);need(p.pending());
          p.move(1,249,119);need(p.pending());p.move(1,250,119);need(!p.pending());
          p.down(2,399,0,400,400,1,8,0);need(!p.pending());
          p.down(1,399,0,400,400,1,8,0);p.move(2,399,0);need(!p.pending());
          UnifiedGameActivity activity=new UnifiedGameActivity();
          activity.beforeStart=()->need(UnifiedMP4Export.menuOpening);
          need(!activity.dispatchTouchEvent(event(0,1,900,50))&&activity.dispatches==1);
          Handler.advance(1999);need(activity.starts==0);Handler.advance(2000);
          need(activity.dispatches==2&&activity.lastAction==MotionEvent.ACTION_CANCEL&&activity.starts==1);
          need(activity.started.target==MainActivity.class&&activity.started.flags==(Intent.FLAG_ACTIVITY_REORDER_TO_FRONT|Intent.FLAG_ACTIVITY_SINGLE_TOP));
          need(activity.dispatchTouchEvent(event(1,1,900,50))&&activity.dispatches==2);
          SystemClock.now=3000;activity.dispatchTouchEvent(event(0,1,900,50));
          SystemClock.now=3500;activity.dispatchTouchEvent(event(2,1,920,50));Handler.advance(6000);need(activity.starts==1);
          activity.failStart=true;activity.dispatchTouchEvent(event(0,1,900,50));Handler.advance(8000);
          need(activity.starts==1&&UnifiedMP4Export.menuOpenFailures==1&&!UnifiedMP4Export.menuOpening);
          activity.failStart=false;activity.dispatchTouchEvent(event(1,1,900,50));
          activity.dispatchTouchEvent(event(0,1,900,50));activity.onPause();Handler.advance(9000);need(activity.starts==1&&activity.pauses==1);
          activity.dispatchTouchEvent(event(0,1,900,50));activity.onDestroy();Handler.advance(12000);need(activity.starts==1&&activity.destroys==1);
          need(MotionEvent.obtained==MotionEvent.recycled);
        }
      }'''
    repo = Path(__file__).resolve().parents[1]
    for name in ("UnifiedGameActivity", "UnifiedMenuGesture"):
        sources[package + name + ".java"] = (repo / unified.UNIFIED_JAVA_ROOT / package / (name + ".java")).read_text()
    paths = []
    for name, raw in sources.items():
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(raw)
        paths.append(path)
    classes = tmp_path / "classes"
    classes.mkdir()
    subprocess.run([javac, "-J-Xmx256m", "--release", "17", "-d", str(classes), *map(str, paths)],
                   capture_output=True, check=True, timeout=30)
    subprocess.run([java, "-Xmx128m", "-cp", str(classes), unified.SERVER_PACKAGE + ".GestureFixture"],
                   capture_output=True, check=True, timeout=30)
