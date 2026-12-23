# Pinned Korean translation refresh

The unified APK and IPA compile Korean ADV and text catalogs from the same
immutable public archive identified by
`data/latest-korean-translations-pin.json`. The current source is
[`CyleAR/ipr-translation-data-ko` at `cb85fac03cd697606620aa3711691fb02a168994`](https://github.com/CyleAR/ipr-translation-data-ko/tree/cb85fac03cd697606620aa3711691fb02a168994).
Its archive is 160873699 bytes with SHA256
`ccce339f498d56d973367318b38443a27a7e4c4841dff7a6d240510e5301590b`.
The upstream archive has no root license or attribution document; provenance
therefore retains `data_terms: NOASSERTION`.

`tools/refresh_korean_translation_bundle.py` verifies the source archive, original
platform manifest and previous translation bundle before producing a fresh
archive. Each output must match its fixed size, SHA256 and package-manifest
SHA256. Both platforms include all 3114 available ADV scripts; the remaining
401 ADV resources retain their Japanese source.

All 667 existing translated image bundles and their proofs are checked and
preserved. No image is drawn or re-encoded. English bundle members retain their
exact bytes. Existing static startup UI images keep their separately pinned
source. The new Korean text catalog supplies generic display strings, including
`サキュ×まほ` → `서큐×마법`. It also holds the [phone call
subtitles](text-translations.md#phone-call-subtitles), including the pauses
between their lines.

The Android input stage downloads the pinned archive next to its unchanged
donor APK. The packager applies the separate frozen Korean master overlay,
builds ADV/text, regenerates the startup receipt, compiles the corresponding
asset pins into BuildConfig, and checks the final three APK assets again.
The iOS input stage preserves the old donor translation bundle as
`bundledTranslations.base.zip`; its build stage produces the refreshed bundle
after preparing server data. Original cohort and Korean master proofs remain
separate.

Prepared resource revisions advance to Android 1100 and iOS 1172. Runtime SDK
revision selection also fingerprints manifest contents, so a Korean-to-Korean
update invalidates the previous translated manifest while retaining accounts and
unrelated cached resources.

The separate frozen `korean-master-refresh-v1` layer updates Korean ordinary and
viewing-mode master packs and all 18 sort variants. Compared with the Korean
packs of the original cohort, 14 tables, 162 rows and 285 text fields change in
each mode. These include Mana's `card-mna-05-casl-04` name, description and
obtain message, and newly translated costume names. Non-text fields and 566
existing payload members retain their bytes. The original latest-cohort proof
remains separate from the Korean refresh proof. Compiled SQLCipher packs are frozen;
the application copies their compressed streams and does not recompile or recompress
them.

The Home Event banners `img_banner_l_event-love-23-1215` (Rei) and
`img_banner_l_event-love-25-0426` (Succu × Magic) have no Korean PNG in either the
previous or current upstream source. They intentionally retain their original
images; this refresh does not generate missing banner artwork.

## From `11ecceb` to `cb85fac`

Previews 2026.11.21.4 to 2026.12.23.2 contain `11ecceb`. The three commits after
it change four files. Stories, images, the UI table and the call subtitles are the
same bytes.

| Source file | Upstream change | In the app |
| --- | --- | --- |
| `Story.json` | One more line break in the title of `st-card-chn-05-goch-00-03` | The title is `래빗 / 하우스에서 / 열심히 해요`, in both modes |
| `ConditionDescription.json` | Names for five conditions that close exchanges on 2026-12-01 | None: the masters of this app have no such conditions |
| `genericTrans/generic.json` | One new line, 14 removed lines (three of them empty) | The compiled catalog has 891 lines instead of 895 |
| `version.txt` | New date | Not used |

Five of the removed lines are not repeated elsewhere in the file. No Korean text
becomes Japanese again:

* Only the server reads these lines, and only for the names and descriptions of the
  Love events. It finds the same two texts as before, and none of the removed lines.
* The client gets item, exchange and help texts from the Korean masters. Every row
  whose Japanese text matches a removed line keeps the Korean text that it had.

So there is no translation that this project has to keep by itself. Compare the two
compiled `text.json` files again at the next refresh, not only the sources.

## What an installed app loads again

| | Bytes |
| --- | --- |
| Story master pack | 1,085,440 |
| Complete resource manifest, for the new revision | 5,776,112 on Android, 5,773,056 on iOS |

The game loads both from the server in the same app, not from the internet. The
manifest names the same 54,800 objects as before, so stories, images and models that
the game already has stay valid. A game of 2026.11.21.4 to 2026.12.22.1 also loads
the 5,877,760 bytes of the Condition pack with the [memorial
banners](gift-and-ticket-gacha.md), as in the update to 2026.12.22.2.

On its first start the server replaces seven files of its data folder and adds one.
It stages the complete data first and needs about 310 MB of free storage for that. It
also unpacks the new language package, about 136 MB. Earlier packages stay beside it,
and Android keeps its 126 MB copy of each package as well.

| First start | Result |
| --- | --- |
| Less than 309,741,514 bytes free | The server does not start and reports `insufficient_space`. Nothing has changed: free the space and start again, or go back to the previous version. |
| The system closes the app while the data is staged | Open the **same new version** again. It continues, with the same amount of space as before. |

Accounts are not touched in either case. After the second case, versions up to
2026.12.23.2 do not start their server until the new version has finished, because they
refuse an unfinished update of other data. Versions with this refresh drop such an
update by themselves, unless it has already begun to replace installed files. Then only
the version that began it can finish it.

## Making the next refresh

1. Download the archive of the new commit. Enter its size, SHA256 and revision in
   `tools/korean_server_data_pin.py` and `data/latest-korean-translations-pin.json`,
   and advance both resource revisions.
2. Run `tools/prepare_korean_master_data.py` with `--previous-overlay` and the
   `data/korean-master-overlay.zip` of the last release. A pack is named after its
   rows, and the game compares only names and sizes. SQLCipher uses a new salt for each
   build, so without this option every changed table since the original cohort would
   get other bytes under a name that is already in use. The compiler reads each old
   pack again and compares all rows before it keeps the bytes.
3. Copy the new overlay and pin to `data/`. A later change of a file in `COMPONENTS`
   needs a new run, because the pin holds the hashes of these files.
4. Build both language packages with `refresh()` of
   `tools/refresh_korean_translation_bundle.py` and enter their sizes and hashes in the
   pin. The command line accepts only packages that the pin already names.
   `ios-unified/runtime_inputs.json` repeats the iOS values.
