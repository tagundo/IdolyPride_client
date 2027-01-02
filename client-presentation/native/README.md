# Client presentation bridge

This independently implemented ARM64 addon consumes the server's presentation
preferences inside the original 6.1.1 game process. It contains no game assets,
account information or Java launcher. The separate Java provider owns loading
this library and forwarding validated loopback preferences; only the call
subtitles and the pictures of photos use the loopback server directly.

`libidoly_presentation.so` exports these static JNI methods on
`game.qualiarts.idolypride.presentation.NativePresentation`:

```java
void start();
boolean configure(int schema, long revision, boolean customGraphics,
    int quality, int fps, float scale, int maxBufferPixel,
    int aaMode, int shadow, boolean expandPhotography);
String status();
boolean configurePlayback(int schema, long revision, boolean waitForOrientation);
String playbackStatus();
```

`configure` validates schema 1 and publishes one mutex-protected immutable
snapshot. It performs no Unity/IL2CPP operation. A true return means accepted,
not applied. Older revisions and conflicting reuse of a revision are rejected.
`start` installs function-entry hooks on a worker after matching the mapped GNU
build ID and every pinned 16-byte function prefix; it never hashes the whole
game library during startup. ShadowHook 2.0.1 UNIQUE mode matches diagnostics.
The library stays pinned while hooks exist. A partial install is rolled back.

All game access occurs from the QualityManager or scene/render callbacks on
the established game thread. Managed references retained between calls use
weak IL2CPP handles. Cameras/controllers/images also require Unity liveness.
The tiny FPS setter and OnDestroy tail branches are not inline-hooked. Actual
FPS uses Unity Application.targetFrameRate, preserving the latest game value
for disabling the override. No preference changes a user snapshot or inventory.

The bridge supports quality 0/10/20/30/40/100, FPS 0/30/60/90/120, finite scale
0.25–2, even maximum dimension 256–4096, AA -1/0/1/2 and actor shadow
0/512/1024/2048/4096. Quality 100 is the original Recording mode. AA affects
only the main base camera; FXAA/SMAA require existing postprocessing. Shadow
requests cannot exceed the device's maximum texture dimension. Additional
camera data is restored immediately after the original initializer returns.
The custom-graphics master switch also gates FPS; a stored 120 remains saved
when disabled but the latest original game cap is restored. Photography
expansion has its own independent switch.

Expanded photography is separate from custom graphics. Main and 360 scene
entry/reset hooks delimit its lifetime. An active target image must point to
the main render target and have full UV coordinates. Original level4/5 images
serialize `applyAspectRatio=false`; the active horizontal image starts at a
fixed 1920x1080, while its direct Main parent stretches with the actual view.
The bridge adjusts only this image's sizeDelta and localPosition to fill that
verified parent. It preserves anchors, pivot, scale, rotation and UVs, without
enabling or creating a fitter. Four weak layout slots retain exact original
values across horizontal/vertical image switches and restore on off, exit,
owner/controller replacement or failure. Later original layout writes take
precedence over the saved override baseline.
Its *unfitted parent RectTransform* supplies the viewport ratio, rather than
the whole Screen or the already fitted 16:9 child. The original renderer
rebuilds its target and its existing resize/LateUpdate path updates the image.
Camera position, rectangle and automatic/manual aspect policy are unchanged.
Only cameras whose aspect automatically follows the actual render target and
whose rectangle is already full are supported. Wider viewports retain the original vertical
FOV; narrower viewports increase vertical coverage to preserve the original
horizontal coverage. The bridge measures the original projection matrix's
four edge rays and the new target's fitted projection, including physical
camera film-gate behavior. It computes the minimum lens expansion that keeps
all four original edges, then verifies those edges in the actual matrix.
Checking only raw `Camera.fieldOfView` is insufficient for a physical lens.
Cinemachine's original physical-camera path writes `Camera.focalLength`
instead of fieldOfView in LateUpdate; both original lens setters are observed
and expansion is reapplied immediately after either write. Both getters expose
the original game lens values to prevent feedback. Exit/off restores the exact
saved physical focal length or nonphysical FOV and controller ratio. Incoming
original lens changes update the baseline. Gate, sensor, lens-shift or camera
projection-model changes cause a fresh measurement at the original ratio.
The bridge never changes Camera.aspect, Camera.rect or Camera.projectionMatrix.

The bridge acknowledges expanded view only after checking actual texture
dimensions, the complete displayed parent rectangle including position,
identity local rotation/unit scale, full UVs, current controller-camera
identity, actual projection-edge containment and projection/target aspect.
Unknown layouts remain `waiting_for_scene`; a fixed 16:9 parent on
a differently shaped window is reported `unsupported`, with expansion
capability false, until its true viewport can be established. It does not infer a
larger viewport from screen orientation, alter HUD layout, move a camera,
stretch a texture, crop UVs, create missing geometry or expand fixed MV video.
Actual Fold/rotation rendering still requires device validation; static
profiles and CPU tests do not establish it.

`status` has only the agreed fixed schema: `schema`, `bridge_version`, actual
applied `revision`, `status`, six capability booleans and seven finite numeric
metrics. Status values are `waiting`, `applied`, `disabled`, `unsupported`,
`waiting_for_scene`, `init_failed`. An acknowledgement revision changes after
game-thread application; publishing preferences never manufactures one.

The source references HoshimiLocalify's documented option contracts and the
original metadata/native interfaces. Its GPLv3 implementation was not copied.
Profile provenance and ABI details are in `profile.json`. This repository's
existing ShadowHook license/third-party notices apply to that dependency.

The separate `/client/playback` schema controls entry/exit orientation waits.
Its default is enabled on Android, physical iOS and Mac/PlayCover. Explicitly
saved preferences are retained.
Enabling the wait uses the original overloads and completion predicates.
Disabling it uses the original public landscape task and its cancellation and
Before/After pipeline, then requires two original Unity frames and a valid
viewport. An already cancelled caller takes the original path. Each transition
latches its mode, so a preference arriving midway applies to the next one.
Neither Screen/Input getters nor Unity time are replaced. The Android profile
pins 76 original functions with 29 hooks; iOS has its separate original profile.
Playback status reports accepted configuration and hook support, rather than
proof that an MV or rotation completed. No Unity call occurs while accepting
or reporting this configuration.

Run the CPU and bounded-profile checks with:

```sh
python -m pytest -q client-presentation/native/tests
```

Native compilation uses cached NDK 26.3.11579264, C++17, `-fexceptions`,
`-fno-rtti`, `-nostdlib++`, and 16 KiB ELF segment alignment. Statically link
the NDK libc++abi archive with hidden archive symbols so RAII restores
temporary fields/TLS if an original IL2CPP call unwinds; no libc++ shared
library is required. Dynamic dependencies are ShadowHook, dl, m and libc. The parent
addon builder owns signing and APK packaging. No runtime/device verification
or installer is included in these native tests.

## Sway above 60 frames per second

The solver of everything that swings steps 1/60 s in every evaluation.
`actor_swing_step.hpp` gives its rows the numbers of a shorter step right before
the two hooked bodies run and puts their own numbers back after them. `Pace`
measures the frames at the engine's clock; an export tells the rate of its own
clock instead. Up to 60 frames per second the step is 1 and nothing is touched.
`tools/audit_actor_swing_step.py` proves the offsets and the four called
functions in both original clients.

## How much of the stage a live shows

`live_view.hpp` turns the angle that Cinemachine writes to the camera of a 3D
live into the one the viewer chose, and tells everybody who asks the angle that
was written. `prepare_live_view()` puts it between the original lens functions
and everything else in `bridge.cpp`, so photography and exports work on the
written angle and need not know about it. An export keeps the choice it started
with. `tools/audit_live_view.py` proves in both original clients where a live
starts, who writes an angle and where the outline asks for it.

## Phone call subtitles

`phone_subtitles.hpp` shows timed lines on the original phone call screen,
on Android and iOS alike. An incoming call, a call from a card, a call from a
message and a replay from the message history all use the same
`Solis.Common.TelephonePresenter`, so one place covers them.

| Hook | Original function | Added after the original |
| --- | --- | --- |
| `phone_talk_step` | `StartTalkModeAsync` step (`MoveNext`) | Note the presenter, the clip name and the sound identity that the step just started. |
| `phone_view_frame` | `TelephoneView.PlayBgLayerAnimation`, once per frame while a call is open | Read the position and show, change or hide the line. |
| `phone_view_finish` | `TelephoneView.ShowFinishTalkView`, when the voice ended | Hide the line. |

The position is `AudioSource.time` of that exact sound. Paused audio, for example
in the background, therefore keeps the same line. The original screen has no
seek, skip or loop, so the position never goes back, even if a stopped source
reports 0 before the screen ends. A line without text is a pause and shows
nothing until the next line. The line also disappears when the talk flag is
cleared, when the sound is no longer active, or when it plays another clip.
Closing a call and opening the next one starts from the new sound identity.

The label is a copy of the original call timer under the same parent, so it has
the game's font, Korean fallback, material and canvas scaling. Its box is
960x140 canvas units at y -232. The canvas always covers 1080x1920 units around
its center, the idol icon ends at -150, the timer starts at -310 and the buttons
at -496, so nothing is covered at any aspect ratio. Text wraps and shrinks from
44 to 30 units. `{user}` becomes the player's name with the game's own
`String.Replace`, as in its messages.

`loopback_http.hpp` downloads the catalog from `/client/phone-subtitles` every two
seconds with the revision in use; the server then normally repeats one header
line. The library does this itself on Android as well, because the unified
package keeps the Java classes of its pinned base client. A failed or invalid
reply keeps the previous catalog. An older server refuses this request and saves
every refusal in its short failure history, so each refusal doubles the wait, up
to 256 seconds; the first good reply restores two seconds. On Android the three
hooks are [optional](#optional-hooks). Any exception in the added work ends the subtitles
of that call only.

`tools/audit_phone_subtitles.py` derives all 17 functions and 11 field offsets of
each platform from the original clients, and compares or rewrites both profiles.
How the label looks, and calls on a real device, have not been checked yet.

## Photo pictures

The game stores the pictures of a photo in the official Firebase storage. Two
functions of `Solis.Common.Photo.PhotoImageFirebase` reach it, and both now use the
local server. Their originals are never called.

| Hook | Original function | Instead |
| --- | --- | --- |
| `photo_upload` | `UploadTextureAsync`, twice for each shot: `<id>` and the thumbnail `<id>_t` | `POST` of the JPEG to `/client/photo-images/<name>` |
| `photo_download_url` | `GetDownloadUrlAsync`, before a picture is shown | the address `http://127.0.0.1:8080/client/photo-images/<name>` |

The route, its answers and the form of a name are agreed in the
[foundation guide](../../docs/feature-foundation.md#agreements-between-topics). Every status
except 200 is a failed upload; the game then shows its own save error, leaves the
photo scene and loses the picked shots. A name of another form, an empty file, an original above
8 MiB or a thumbnail above 1 MiB fails without a request. The original first argument
chooses between two official buckets and is ignored, because the server knows the
player's picture by its name alone. An address does not prove that the file exists: a missing
picture is a 404 and stays blank.

Both functions return a finished `UniTask`, so the game's 20-second timeout dialog cannot
appear. The upload runs on the game thread. Connecting, sending and the reply
share one limit of two seconds, so one shot holds a frame for at most four. The
collector on Android stops threads with signals; an interrupted wait continues until
that limit.

After both hooks are installed, the polling thread asks `GET /client/photo-images` until
the server answers 200, then stays silent until it has found the server gone and
asks again. The server thereby knows that this client can save photos before it
offers the photo tutorial. Refusals double the wait as for the subtitles.

`resource_can_reach` lets the finished download of a local object or picture pass the
game's Internet check on Android and iOS; see [its history](../../docs/android-local-resources-v0.3.28.md).

## The same idol in several places

`same_idol_pick.hpp` lets a further tap in the selection screen of the photography live tab put the same idol in another place of a 3D MV
(on only after the server's answer in the viewing mode). On Android its eleven entries are compared with the running image and its ten
hooks are installed all or none, apart from the pinned profile. On iOS they are the optional set `extra_pick` of the gateway plan, and
the position sheet is hooked at the handler of its button, into which the compiler merged the method. A remembered screen is read again
only through the kernel (`process_vm_readv`, `vm_read_overwrite`), because it may be gone. `tools/audit_same_idol_pick.py` derives the
iOS rows and proves the object offsets of the header in both clients. What to press and the limits are in
[the guest page](../../docs/guest-performers.md). On the song screen, `PlaceOutfits` maps the sorted costume cells to
their original stage positions. Confirmation reads the selected costume and hair in stage order. On return from
the MV, the game can recreate the song screen with one preference per idol. The bridge retains the projected looks
of repeated idols for the same ordered cast until the user picks a new cast, including any unchanged default.

## Korean labels

`label_layout.hpp` repairs the place of Hangul in labels that `Qua.UI.FitToChild` sizes.
Cause, affected labels and limits are in [their own page](../../docs/korean-labels.md).
Position alone is enough: the hidden mesh has the pivot of the text, and these labels change
their size only inside the hooked function.

## Optional hooks

Subtitles, photo pictures, labels and the iOS download check stay apart from the graphics
hooks and the MV export:

- Android installs them from separate tables after the MV export has certified its own
  hooks. A set is complete or it is removed.
- iOS adds their gateways after all earlier ones, so no gateway or data slot has
  moved. The start check drops only the damaged set of labels, photos, downloads or repeated idols. A
  damaged subtitle entry still stops the whole library, like every older one.

`tools/audit_photo_labels.py` derives the five Android and six iOS functions, and
`tools/audit_ios_mp4_static_gateways.py` compares every earlier version of the iOS
profile byte for byte. Neither the look of the labels nor saving a photo has been
checked on a real device.

## Shared resource reads in unified applications

The unified server configures a fresh app-private request/response directory and
epoch before starting Unity. Android arms the five SDK cache hooks in ShadowHook's
post-library-init callback; iOS uses the signed offline gateway plan. The public
static `OctoManager.Setup(OctoFullSettings, bool)` selects `OctoFullCache=2` with
the original byte setter. Standalone clients without broker configuration retain
the original SDK setup.

`PreDownload` captures strong handles on the SDK thread. A native worker sends an
80-byte identity request to the private broker and polls its bounded response.
The Python worker resolves only the active manifest and verifies/downloads one
canonical raw file. A named symlink preserves the SDK bucket, MD5 filename and
resource extension. Native checks its inode, size, readonly mode, single link,
mtime and ctime without hashing on Unity's thread. `Downloader.Update` replays
the original `PreDownload` and releases handles on that same SDK thread.
The original bundle header decoder and local `file://` resource readers remain
in use; no replacement loader or permanent SDK cache copy is needed on this path.

The first implementation admits up to **8192** distinct published identities and
**32** private view prefixes per process, with **64** pending requests. Published
index entries are never evicted, so an earlier `Latest` result retains its path
through asynchronous loading. Prefix deduplication keeps the index below3MiB.
A new server epoch rejects old responses and drains captured arguments through
the original fallback on the SDK thread. Already published exact-content paths
remain usable for pending file-path continuations.

When admission limits, unsupported metadata, a failed broker request or the
five-minute request deadline prevent sharing, the original HTTP/cache path is
used. That fallback can retain a separate SDK copy. This is a bounded shared-read
implementation, not a claim that every file in an unlimited catalog is shared.
Native diagnostics include `index_entries`, `index_limit`, `pending_limit`,
`capacity_fallbacks`, preparation/replay/fallback counts and readiness.

Reproduce the Android library using `build_native.py --output <library>
--source-commit <exact-base-commit> --ndk <NDK26.3.11579264>`. The receipt records
all source hashes before/after compilation, dependency pins and16KiB ELF alignment.
Host tests use actual native queue/IPC/replay code with fake IL2CPP handles and a
real manifest-controlled Python broker. Physical-device and LiveContainer/PlayCover
validation remain separate requirements.
