# Prepared UI and story text

Japanese, Korean and English use prepared language data. The game does not run
a translation engine, read translation files or replace every displayed string
in a frame callback. The fixed UI language belongs to the installed client;
the server language selects the corresponding master packs and story scripts.
Use the matching client and server language.

## Built-in UI

The original 6.1.1 I18n configuration resolves a built-in TextAsset. Android
stores it separately in `assets/bin/Data/dc5a3280fad6542929a0daf3a3736d29`;
iOS stores TextAsset 377 inside `Data/resources.assets`. Both contain exactly
the same encoded CSV. The original reader supports a plaintext CSV beginning
with `KEY,`, so a prepared language table can use that existing reader without
new text setter hooks. Serialized object identity, name and references remain
unchanged; the asset writer owns size/alignment changes.

The stock CSV parser handles quoted fields, commas, doubled quotes and leading
whitespace. Its caller converts literal `\n` to a newline. Translated values
therefore encode actual CR/LF as `\n` and quote changed fields; the original
header, comments and untranslated logical records retain their source bytes.
The original parser does not support literal newlines inside a quoted field.

The stock table has 4,199 keys. The pinned Korean source supplies 4,198 nonempty
translations with one original fallback; the English source matches 4,185
stock keys, with 17 empty or missing fallbacks. Equal source and translation
values do not require a rewrite. These counts describe the keyed UI table,
not every prefab, image or string in the game. Generic Localify dictionaries
remain build input: a matching metadata literal can also be a comparison
operand, so only independently audited display literal indexes may be patched.
There is no implicit patch-all mode.

## Story scripts

ADV scripts are UTF-8 Octo `resources` objects, not Unity asset bundles.
`resource_translation_build` prepares the script bytes and their complete
platform manifest together. Each changed script receives a distinct local
object identity, generation, size and MD5. Original resource files and manifests
remain immutable. `ResourceTranslation` checks that only the six authorized
ADV integrity fields changed and rejects unrelated resource, bundle, dependency
or gameplay changes.

The optional platform package installs under the selected resource library,
normally `Downloads/IdolyPride/translations`. It contains Korean and English
platform directories with `manifest.pb`, `manifest.json` and `objects.zip`.
The installer validates the complete package and file hashes before atomically
selecting an immutable version through its platform pointer. Original Japanese
resources and the ordinary resource cache are preserved.

At server preparation the selected language manifest and compressed archive
are opened once. A requested translated script enters the existing guarded
cache seed path, which verifies its complete size and MD5 before atomic
publication. It works when public resource downloads are disabled. Missing or
corrupt local language objects cannot fall through to the public CDN. The
client receives the normal encrypted manifest and verifies the declared object
hash; no SDK checksum check is skipped.

Language changes, including returning to Japanese, advance a small persistent
resource revision. An authenticated request for an older revision receives a
complete updated snapshot. Reopening the same prepared language reuses its
revision. This avoids retaining a previous language through the SDK cache.

The prepared archive contains 3,492 ADV records. Korean changes 3,091 scripts
and leaves 401 missing scripts in Japanese. English changes 3,093; 398 source
scripts are byte-identical to the original and one is absent. The [refreshed
Korean bundle](korean-translation-refresh.md) of the unified apps contains 3,515
records and changes 3,114 of them; the same 401 stay in Japanese.
Source coverage does not imply that every line within every supplied script
has been translated. The manifest records the exact source revision and output
hashes.

## Sources and limits

The Korean stories and `text.json`, with the call subtitles, come from the
CyleAR-linked translation repository at `11ecceb451833b81c614f666a3667be0d08e0281`,
which [the refresh page](korean-translation-refresh.md) describes. The Korean
text and images built into the client still come from its older revision
`f6e5689bcd6878d962996edfd390c1442b926c0f`. English comes from
`Project-Hoshimi/ipr-translation-data-en` at
`aa0993d34843bd8fad503a84ee75392ec6058246`. Repository identity, immutable
revision, input/output hashes and `NOASSERTION` data terms are retained. The
runtime module license is not used to invent a license for all translation data.

ADV story text uses the game's existing story display. The original phone voice
has no subtitle asset, so calls use the display described below.

## Phone call subtitles

The phone subtitle feed becomes the `phone` group of `text.json`: audio clip
name to timed lines. Revision `11ecceb` lists 539 clips, but 131 of them have no
text. 408 clips with 5,008 lines remain. 404 of the 549 calls in the original
`Telephone` master have Korean subtitles; the other 145 keep the original
screen. There is no Japanese or English data.

17 of these clips also contain 19 lines without text. They mark a pause, for
example while the player answers, and end the line before them. The build keeps
them and stops with an error, naming the clip, when the client would refuse a
line or a clip name.

At start the server takes the group of the selected game language and serves it
to the client on `GET /client/phone-subtitles?revision=<16 hex digits>`
(loopback only). A client that already has the revision only gets the header
line again. `src/idoly_local/phone_subtitles.py` describes the format and
refuses a catalog that the client would reject. A refused catalog is logged and
replaced by an empty one; the server still starts.

The native bridge shows the line while the call plays. See "Phone call
subtitles" in [its README](../client-presentation/native/README.md). There is
no separate on/off setting: Japanese and English show no subtitles.

Only the unified Android app and the iOS app contain this catalog, because their
builds refresh the Korean bundle. The separate Android server still packs the
earlier bundle without `text.json`: calls work there, but show no subtitles.

Host tests verify CSV semantics, manifest consistency, offline cache import,
corrupt-data rejection and language revision changes. They do not establish
physical device rendering or complete visual translation coverage.
