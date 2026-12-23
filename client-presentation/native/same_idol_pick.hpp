// The same idol in several places of a 3D MV, chosen in the original selection
// screen of the photography live tab (Android and iOS 6.1.1 arm64).
//
// The original screen keeps the cast per place and never asks whether an idol
// stands twice; only the tile tap prevents it, because a tap on a chosen tile
// always removes her. Four small corrections are enough:
//   tile tap      a chosen tile adds her to the next free place while one is free
//   every place   leaving the tab empties also the places that no tile shows
//   place tap     removes the idol of exactly that place, then shows her last
//                 remaining place on the tile
//   position sheet stays closed while equal idols are in the cast, because its
//                 lookup by character leaves an empty place and then fails
// On the later song screen PlaceOutfits maps costume sheet rows back to
// stage positions and supplies the selected ActorCostume during confirmation.
// tools/audit_same_idol_pick.py checks the offsets and entries on both platforms.
#pragma once
#ifndef IDOLY_DARWIN_BRIDGE
#include <atomic>
#include <cstddef>
#include <cstdint>
#include <cstring>
#endif

namespace idoly::presentation::same_idol_pick {
// The Android entries; those of iOS are in ios_profile.hpp.
struct Pin { const char *name; uintptr_t rva; unsigned char bytes[16]; };
inline constexpr Pin live_initialize{"Solis.OutGame.PhotographyTopScreenPresenter.InitializeAsync", 0x59c1dbcu,
    {0xff, 0xc3, 0x01, 0xd1, 0xfe, 0x5f, 0x04, 0xa9, 0xf6, 0x57, 0x05, 0xa9, 0xf4, 0x4f, 0x06, 0xa9}};
inline constexpr Pin tile_click{"Solis.OutGame.PhotographyCharacterSelectListPresenter.OnClickCell", 0x59a2744u,
    {0xfe, 0x6f, 0xbb, 0xa9, 0xfa, 0x67, 0x01, 0xa9, 0xf8, 0x5f, 0x02, 0xa9, 0xf6, 0x57, 0x03, 0xa9}};
inline constexpr Pin place_reset{"Solis.OutGame.PhotographyCharacterSelectListPresenter.ResetCell", 0x59a31acu,
    {0xff, 0xc3, 0x01, 0xd1, 0xfe, 0x5f, 0x04, 0xa9, 0xf6, 0x57, 0x05, 0xa9, 0xf4, 0x4f, 0x06, 0xa9}};
inline constexpr Pin all_reset{"Solis.OutGame.PhotographyCharacterSelectListPresenter.ResetCells", 0x59a2fccu,
    {0xff, 0x03, 0x02, 0xd1, 0xfe, 0x23, 0x00, 0xf9, 0xf8, 0x5f, 0x05, 0xa9, 0xf6, 0x57, 0x06, 0xa9}};
inline constexpr Pin position_sheet{"Solis.OutGame.LivePhotographyScreenPresenter.OpenCharacterPositionSheetAsync", 0x59b5fccu,
    {0xff, 0x03, 0x02, 0xd1, 0xfe, 0x2b, 0x00, 0xf9, 0xf6, 0x57, 0x06, 0xa9, 0xf4, 0x4f, 0x07, 0xa9}};
inline constexpr Pin song{"Solis.OutGame.LivePhotographyScreenPresenter.InitializeAsync", 0x59b4b88u,
    {0xff, 0x43, 0x02, 0xd1, 0xfe, 0x5f, 0x06, 0xa9, 0xf6, 0x57, 0x07, 0xa9, 0xf4, 0x4f, 0x08, 0xa9}};
inline constexpr Pin row{"Solis.OutGame.LivePhotographyScreenPresenterBase`3/<>c__DisplayClass32_0.<SetupCostumeSheet>b__2", 0x7e22784u,
    {0xff, 0xc3, 0x00, 0xd1, 0xfe, 0x57, 0x01, 0xa9, 0xf4, 0x4f, 0x02, 0xa9, 0x55, 0x12, 0x01, 0x90}};
inline constexpr Pin replace{"Solis.OutGame.CostumeSheetPresenter.<Bind>b__5_0", 0x51e94a8u,
    {0xfe, 0x57, 0xbe, 0xa9, 0xf4, 0x4f, 0x01, 0xa9, 0x95, 0x73, 0x02, 0xf0, 0xa8, 0xf2, 0x44, 0x39}};
inline constexpr Pin change{"Solis.OutGame.LivePhotographyScreenPresenterBase`3.<OnCostumeChange>b__31_1", 0x6ca19a4u,
    {0xfe, 0x57, 0xbe, 0xa9, 0xf4, 0x4f, 0x01, 0xa9, 0x08, 0x00, 0x40, 0xf9, 0xf5, 0x03, 0x01, 0xaa}};
inline constexpr Pin actor{"Solis.OutGame.LivePhotographyScreenPresenter/<>c__DisplayClass18_0.<OnExecuteConfirmSheetAsync>b__0", 0x59b65c4u,
    {0xfe, 0x4f, 0xbf, 0xa9, 0x00, 0x08, 0x40, 0xf9, 0x60, 0x01, 0x00, 0xb4, 0x08, 0x00, 0x40, 0xf9}};
// Called, not hooked.
inline constexpr Pin set_selected_index{"Solis.OutGame.PhotographyCharacterSelectListCellModel.set_SelectedIndex", 0x59a0a98u,
    {0xfe, 0x57, 0xbe, 0xa9, 0xf4, 0x4f, 0x01, 0xa9, 0xf5, 0x35, 0x02, 0xf0, 0xa8, 0xfe, 0x5d, 0x39}};
inline constexpr const Pin *pins[] = {&live_initialize, &tile_click, &place_reset, &all_reset, &position_sheet,
                                     &song, &row, &replace, &change, &actor, &set_selected_index};

// PhotographyTopScreenPresenter, the screen with the tabs: the page of the live tab. The original sheet goes the
// same way from the screen to the list (0x59b9a44, 0x59b9a54). The page of the schedule tab is the next field.
// The class with "Live" in its name, LivePhotographyScreenPresenter, is the later screen that picks the song.
inline constexpr size_t screen_live_page = 0xf8;
// PhotographyTopPagePresenterBase`1: the tile list (0x65355dc, before the call of its Initialize).
inline constexpr size_t presenter_list = 0xb8;
// PhotographyCharacterSelectListPresenter (Initialize 0x59a15c0..0x59a1744, OnClickCell, ResetCell).
inline constexpr size_t list_tiles = 0x38;   // Dictionary<string, ValueTuple<tile, int>>
inline constexpr size_t list_cast = 0x48;    // ReactiveCollection<UserCharacter>, one entry per place
inline constexpr size_t list_places = 0x58;  // int, the number of places
// Tile presenter and its model (0x59a27e4, 0x59a2808, get_SelectedIndex 0x59a0a7c).
inline constexpr size_t tile_model = 0x28, model_character = 0x10, model_index = 0x18, property_value = 0x10;
// Character and UserCharacter both carry the character id here (0x59a292c, 0x59a2f9c).
inline constexpr size_t character_id = 0x18;
// Collection<T>.items (0x81e46e4); List<T>._items and _size (0x59a2834, 0x59a2848); array length and first element.
inline constexpr size_t collection_items = 0x10, list_items = 0x10, list_size = 0x18, array_length = 0x18, array_first = 0x20;
// Dictionary: entries and count (0x651cb60, 0x651cb50); an entry is 32 bytes with its hash first and the tile at 0x10 (0x651cb84..0x651cb94).
inline constexpr size_t dictionary_entries = 0x18, dictionary_count = 0x20, entry_size = 32, entry_tile = 0x10;
// System.String: length, then UTF-16.
inline constexpr size_t text_length = 0x10, text_first = 0x14;
inline constexpr int32_t max_places = 5, max_tiles = 512, max_id = 64;

template <class T> T at(const void *object, size_t offset) {
    T value;
    std::memcpy(&value, static_cast<const char *>(object) + offset, sizeof value);
    return value;
}
inline void put(void *object, size_t offset, int32_t value) { std::memcpy(static_cast<char *>(object) + offset, &value, sizeof value); }

inline bool same_text(const void *left, const void *right) {
    if (!left || !right) return false;
    if (left == right) return true;
    const int32_t size = at<int32_t>(left, text_length);
    return size > 0 && size <= max_id && size == at<int32_t>(right, text_length)
        && !std::memcmp(static_cast<const char *>(left) + text_first, static_cast<const char *>(right) + text_first, size_t(size) * 2);
}
inline const void *id_of(const void *character) { return character ? at<const void *>(character, character_id) : nullptr; }

// The song screen takes the cast in stage order. Its costume sheet sorts
// (UserCharacter, index) for display but keeps that original index in each row.
inline constexpr size_t song_cast = 0xd8, row_owner = 0x18, row_user = 0x10, row_place = 0x18;
inline constexpr size_t event_new_actor = 0x10, confirm_owner = 0x10;

struct Cast { void *const *places = nullptr; int32_t count = 0; };
// False for anything but the list the original builds: one entry per place.
inline bool cast_of(const void *list, Cast &cast) {
    const void *collection = list ? at<const void *>(list, list_cast) : nullptr;
    const void *items = collection ? at<const void *>(collection, collection_items) : nullptr;
    const void *array = items ? at<const void *>(items, list_items) : nullptr;
    if (!array) return false;
    const int32_t size = at<int32_t>(items, list_size);
    if (size < 1 || size > max_places || size != at<int32_t>(list, list_places) || at<uint64_t>(array, array_length) < uint64_t(size)) return false;
    cast.places = reinterpret_cast<void *const *>(static_cast<const char *>(array) + array_first);
    cast.count = size;
    return true;
}
inline int32_t free_place(const Cast &cast) {
    for (int32_t i = 0; i < cast.count; ++i) if (!cast.places[i]) return i;
    return -1;
}
inline int32_t last_place(const Cast &cast, const void *id) {
    for (int32_t i = cast.count; i-- > 0;) if (cast.places[i] && same_text(id_of(cast.places[i]), id)) return i;
    return -1;
}
inline bool repeated(const Cast &cast) {
    for (int32_t i = 0; i < cast.count; ++i)
        for (int32_t j = i + 1; cast.places[i] && j < cast.count; ++j)
            if (cast.places[j] && same_text(id_of(cast.places[i]), id_of(cast.places[j]))) return true;
    return false;
}
inline void *model_of_tile(const void *tile) { return tile ? at<void *>(tile, tile_model) : nullptr; }
inline void *index_of_model(const void *model) { return model ? at<void *>(model, model_index) : nullptr; }
// The model of the tile that shows this character.
inline void *model_of_id(const void *list, const void *id) {
    const void *tiles = list ? at<const void *>(list, list_tiles) : nullptr;
    const void *entries = tiles ? at<const void *>(tiles, dictionary_entries) : nullptr;
    const int32_t count = tiles ? at<int32_t>(tiles, dictionary_count) : 0;
    if (!entries || !id || count < 1 || count > max_tiles || at<uint64_t>(entries, array_length) < uint64_t(count)) return nullptr;
    for (int32_t i = 0; i < count; ++i) {
        const char *entry = static_cast<const char *>(entries) + array_first + size_t(i) * entry_size;
        if (at<int32_t>(entry, 0) < 0) continue; // a removed entry
        void *model = model_of_tile(at<const void *>(entry, entry_tile));
        if (model && same_text(id_of(at<const void *>(model, model_character)), id)) return model;
    }
    return nullptr;
}

// A tap on a tile. `original` is called exactly once; `set_index(model, place)` is the original setter.
// With a free place a chosen tile adds her once more. With a full cast the original removes the place
// her tile shows, and the tile then shows the last place she still has.
template <class Original, class SetIndex> void click(void *list, void *tile, bool adds, Original original, SetIndex set_index) {
    Cast cast;
    void *model = model_of_tile(tile), *index = index_of_model(model);
    if (!adds || !index || !cast_of(list, cast)) return original();
    const int32_t shown = at<int32_t>(index, property_value);
    const void *id = id_of(at<const void *>(model, model_character));
    if (shown < 0 || shown >= cast.count || !same_text(id_of(cast.places[shown]), id)) return original();
    if (free_place(cast) < 0) {
        original();
        const int32_t rest = cast_of(list, cast) ? last_place(cast, id) : -1;
        if (rest >= 0 && at<int32_t>(index, property_value) < 0) set_index(model, rest);
        return;
    }
    // The original takes a tile without a place as not chosen and gives her the first free place.
    put(index, property_value, -1);
    original();
    if (at<int32_t>(index, property_value) < 0) put(index, property_value, shown); // nothing was added
}

// A tap on a place. `original` is called exactly once; `set_index(model, place)` is the original setter.
template <class Original, class SetIndex> void reset(void *list, int32_t place, bool live, Original original, SetIndex set_index) {
    Cast cast;
    if (!live || !cast_of(list, cast) || place < 0 || place >= cast.count || !cast.places[place]) return original();
    const void *id = id_of(cast.places[place]);
    void *model = model_of_id(list, id), *index = index_of_model(model);
    if (!index) return original();
    // The original clears the place of the tile that shows this number, so her tile shows it for the call.
    const int32_t shown = at<int32_t>(index, property_value);
    // An ordinary cast gets the original alone: nothing is written. The tile of an idol who stood twice
    // while the switch went off can show no place although she still has one.
    if (shown == place && !repeated(cast)) return original();
    put(index, property_value, place);
    original();
    if (!cast_of(list, cast) || place >= cast.count) return;
    if (cast.places[place]) { put(index, property_value, shown); return; } // the original did not remove her
    const int32_t rest = last_place(cast, id);
    if (rest >= 0 && at<int32_t>(index, property_value) != rest) set_index(model, rest);
}

// Leaving the tab and the checkbox for the original members empty every place. The original empties the one place
// that each tile shows, so the others of an idol who stands twice would stay in the cast without being seen.
template <class Original, class ResetPlace, class SetIndex> void reset_all(void *list, Original original, ResetPlace reset_place, SetIndex set_index) {
    Cast cast;
    const bool hidden = cast_of(list, cast) && repeated(cast);
    original();
    for (int32_t place = 0; hidden && cast_of(list, cast) && place < cast.count; ++place)
        if (cast.places[place]) reset(list, place, true, [&] { reset_place(place); }, set_index);
}

// The position sheet finds places by the first equal character of this list.
inline bool sheet_blocked(const void *list) {
    Cast cast;
    return cast_of(list, cast) && repeated(cast);
}

// The server answers exactly this while the switch is on.
inline bool allowed(const char *reply) { return reply && !std::strcmp(reply, "{\"enabled\":true}"); }

// Only the tile list of the live tab is touched; the other tabs share its class.
// The screen with the tabs is remembered as an address while one of its own
// methods runs. It may be gone at a later tap, so it is read again only through
// `read(address, &pointer)`, which copies one pointer without faulting. It must
// still be an object of the same class, and its live page must hold the list.
struct Session {
    std::atomic<const void *> presenter{nullptr}, kind{nullptr};
    std::atomic<bool> on{false};
    void enter(const void *owner) {
        if (!owner) return;
        kind.store(at<const void *>(owner, 0), std::memory_order_release);
        presenter.store(owner, std::memory_order_release);
    }
    template <class Read> const void *list(Read read) const {
        const void *owner = presenter.load(std::memory_order_acquire), *type = nullptr, *page = nullptr, *found = nullptr;
        return owner && read(owner, &type) && type && type == kind.load(std::memory_order_acquire)
            && read(static_cast<const char *>(owner) + screen_live_page, &page) && page
            && read(static_cast<const char *>(page) + presenter_list, &found) ? found : nullptr;
    }
    template <class Read> bool live(const void *candidate, Read read) const { return candidate && list(read) == candidate; }
    template <class Read> bool adds(const void *candidate, Read read) const { return on.load(std::memory_order_acquire) && live(candidate, read); }
};
}
