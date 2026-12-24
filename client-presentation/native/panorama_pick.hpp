// The same idol in several places of a 360 LIVE, each with her own outfit
// (Android and iOS 6.1.1 arm64).
//
// The stage of 360 LIVE takes its performers by place, so only the sheet that picks them
// needs corrections. They follow same_idol_pick.hpp, with two differences: a tile keeps its
// number itself, and people and outfits are chosen on one sheet. An outfit therefore belongs
// to a place until somebody else stands there, instead of being dropped with every tap.
//   tile tap    a chosen tile adds her to the next free place while one is free
//   place tap   removes the idol of exactly that place
//   every place the checkbox for the original members empties the places without a tile too
//   figures, costume sheet, confirmation   show and send the outfit of the place
// tools/audit_panorama_pick.py checks the offsets and entries on both platforms.
#pragma once
#include "same_idol_pick.hpp"

namespace idoly::presentation::panorama_pick {
namespace base = same_idol_pick;
using base::Cast; using base::Pin; using base::at; using base::put;
// The Android entries; those of iOS are in ios_profile.hpp.
inline constexpr Pin sheet_open{"Solis.OutGame.PanoramaCharacterSelectSheetPresenter.InitializeCharacterList", 0x591c400u,
    {0xfe, 0x4f, 0xbf, 0xa9, 0x01, 0x28, 0x00, 0xf9, 0x01, 0x03, 0x00, 0xb4, 0x28, 0x14, 0x40, 0xf9}};
inline constexpr Pin tile_click{"Solis.OutGame.PanoramaCharacterSelectListPresenter.OnClickCell", 0x5919ba0u,
    {0xfe, 0x6f, 0xbb, 0xa9, 0xfa, 0x67, 0x01, 0xa9, 0xf8, 0x5f, 0x02, 0xa9, 0xf6, 0x57, 0x03, 0xa9}};
inline constexpr Pin place_reset{"Solis.OutGame.PanoramaCharacterSelectListPresenter.ResetCell", 0x591a688u,
    {0xff, 0x03, 0x02, 0xd1, 0xfe, 0x67, 0x04, 0xa9, 0xf8, 0x5f, 0x05, 0xa9, 0xf6, 0x57, 0x06, 0xa9}};
inline constexpr Pin all_reset{"Solis.OutGame.PanoramaCharacterSelectListPresenter.ResetCells", 0x591a45cu,
    {0xff, 0x43, 0x02, 0xd1, 0xfe, 0x23, 0x00, 0xf9, 0xfa, 0x67, 0x05, 0xa9, 0xf8, 0x5f, 0x06, 0xa9}};
inline constexpr Pin figure{"Solis.OutGame.PhotographySelectedCharacterListPresenter.SetSDCharacterAsync", 0x59a7758u,
    {0xff, 0xc3, 0x02, 0xd1, 0xfe, 0x33, 0x00, 0xf9, 0xfa, 0x67, 0x07, 0xa9, 0xf8, 0x5f, 0x08, 0xa9}};
inline constexpr Pin row{"Solis.OutGame.PanoramaCharacterSelectSheetPresenter.<SetupCostumeSheet>b__32_2", 0x591dc1cu,
    {0xff, 0xc3, 0x00, 0xd1, 0xfe, 0x57, 0x01, 0xa9, 0xf4, 0x4f, 0x02, 0xa9, 0x15, 0x3a, 0x02, 0xd0}};
inline constexpr Pin change{"Solis.OutGame.PanoramaCharacterSelectSheetPresenter.<OnOpenCostumeChangeSheet>b__31_2", 0x591dbf8u,
    {0xfe, 0x0f, 0x1f, 0xf8, 0xe1, 0x00, 0x00, 0xb4, 0x00, 0x2c, 0x40, 0xf9, 0xa0, 0x00, 0x00, 0xb4}};
inline constexpr Pin actor{"Solis.OutGame.PanoramaMusicSelectScreenPresenter/<>c__DisplayClass17_0.<OnExecuteConfirmSheetAsync>b__0", 0x59236a8u,
    {0xfe, 0x4f, 0xbf, 0xa9, 0x00, 0x08, 0x40, 0xf9, 0x80, 0x01, 0x00, 0xb4, 0xf3, 0x03, 0x01, 0xaa}};
inline constexpr const Pin *pins[] = {&sheet_open, &tile_click, &place_reset, &all_reset, &figure, &row, &change, &actor};

// PanoramaCharacterSelectSheetPresenter: the figures above the tiles, and the tiles.
inline constexpr size_t sheet_figures = 0x38, sheet_list = 0x40;
// PanoramaCharacterSelectListPresenter: its pages, one UserCharacter per place, and the number of places.
inline constexpr size_t list_pages = 0x30, list_cast = 0xb8, list_places = 0xc8;
// A page leads to its tiles: presenter, model, item (ResetCell 0x591a774, 0x591a77c, 0x591a784).
inline constexpr size_t page_model = 0x30, model_item = 0x10, item_tiles = 0x10;
// PanoramaCharacterSelectListItemModel.PanoramaCharacter
inline constexpr size_t tile_index = 0x10, tile_character = 0x18;
// Every change of the original ends with this virtual method, which draws the pages again (0x5919e90).
inline constexpr size_t list_draw = 0x358, list_draw_method = 0x360;
inline constexpr int32_t max_places = 8, max_pages = 64, max_tiles = 64;

// False for anything but the list the original builds: one entry per place.
inline bool panorama_cast_of(const void *list, Cast &cast) {
    const void *collection = list ? at<const void *>(list, list_cast) : nullptr;
    const void *items = collection ? at<const void *>(collection, base::collection_items) : nullptr;
    const void *array = items ? at<const void *>(items, base::list_items) : nullptr;
    if (!array) return false;
    const int32_t size = at<int32_t>(items, base::list_size);
    if (size < 1 || size > max_places || size != at<int32_t>(list, list_places) || at<uint64_t>(array, base::array_length) < uint64_t(size)) return false;
    cast.places = reinterpret_cast<void *const *>(static_cast<const char *>(array) + base::array_first);
    cast.count = size;
    return true;
}
// The tile of this character, found the way the original walks over its pages.
inline void *tile_of(const void *list, const void *id) {
    const void *pages = list ? at<const void *>(list, list_pages) : nullptr;
    const void *array = pages ? at<const void *>(pages, base::list_items) : nullptr;
    const int32_t count = pages ? at<int32_t>(pages, base::list_size) : 0;
    if (!array || !id || count < 1 || count > max_pages || at<uint64_t>(array, base::array_length) < uint64_t(count)) return nullptr;
    for (int32_t i = 0; i < count; ++i) {
        const void *step = at<const void *>(array, base::array_first + size_t(i) * sizeof(void *));
        for (size_t offset : {page_model, model_item, item_tiles}) step = step ? at<const void *>(step, offset) : nullptr;
        const uint64_t tiles = step ? at<uint64_t>(step, base::array_length) : 0;
        for (uint64_t k = 0; k < tiles && k < uint64_t(max_tiles); ++k) {
            void *tile = at<void *>(step, base::array_first + size_t(k) * sizeof(void *));
            if (tile && base::same_text(base::id_of(at<const void *>(tile, tile_character)), id)) return tile;
        }
    }
    return nullptr;
}

// A tap on a tile. `original` is called exactly once; `draw` draws the pages again.
template <class Original, class Draw> void click(void *list, void *tile, bool adds, Original original, Draw draw) {
    Cast cast;
    if (!adds || !tile || !panorama_cast_of(list, cast)) return original();
    const int32_t shown = at<int32_t>(tile, tile_index);
    const void *id = base::id_of(at<const void *>(tile, tile_character));
    if (shown < 0 || shown >= cast.count || !base::same_text(base::id_of(cast.places[shown]), id)) return original();
    if (base::free_place(cast) < 0) {
        original();
        const int32_t rest = panorama_cast_of(list, cast) ? base::last_place(cast, id) : -1;
        if (rest >= 0 && at<int32_t>(tile, tile_index) < 0) { put(tile, tile_index, rest); draw(); }
        return;
    }
    // The original takes a tile without a place as not chosen and gives her the first free place.
    put(tile, tile_index, -1);
    original();
    if (at<int32_t>(tile, tile_index) < 0) put(tile, tile_index, shown); // nothing was added
}

// A tap on a place. `original` is called exactly once.
template <class Original, class Draw> void reset(void *list, int32_t place, Original original, Draw draw) {
    Cast cast;
    if (!panorama_cast_of(list, cast) || place < 0 || place >= cast.count || !cast.places[place]) return original();
    const void *id = base::id_of(cast.places[place]);
    void *tile = tile_of(list, id);
    if (!tile) return original();
    // The original empties the place of the tile that shows this number, so her tile shows it for the call.
    const int32_t shown = at<int32_t>(tile, tile_index);
    if (shown == place && !base::repeated(cast)) return original();
    put(tile, tile_index, place);
    original();
    if (!panorama_cast_of(list, cast) || place >= cast.count) return;
    if (cast.places[place]) { put(tile, tile_index, shown); return; } // the original did not remove her
    const int32_t rest = base::last_place(cast, id);
    if (rest >= 0 && at<int32_t>(tile, tile_index) != rest) { put(tile, tile_index, rest); draw(); }
}

// The original empties the one place that each tile shows.
template <class Original, class ResetPlace, class Draw> void reset_all(void *list, Original original, ResetPlace reset_place, Draw draw) {
    Cast cast;
    const bool hidden = panorama_cast_of(list, cast) && base::repeated(cast);
    original();
    for (int32_t place = 0; hidden && panorama_cast_of(list, cast) && place < cast.count; ++place)
        if (cast.places[place]) reset(list, place, [&] { reset_place(place); }, draw);
}

// The outfit of each place, kept while the same idol stands there, also over the way to the stage and back.
// `Calls` keeps an ActorCostume alive: retain(object), target(handle), release(handle).
template <class Calls> struct Outfits {
    struct Place {
        int32_t length = 0;
        char16_t id[base::max_id]{};
        uint32_t actor = 0;
        bool is(const void *other) const {
            return other && length > 0 && at<int32_t>(other, base::text_length) == length
                && !std::memcmp(id, static_cast<const char *>(other) + base::text_first, size_t(length) * 2);
        }
    } places[max_places];
    int32_t order[max_places]{}, rows = 0, next = 0, count = 0;
    const void *confirmation = nullptr;

    void drop(Place &place) { if (place.actor) Calls::release(place.actor); place.actor = 0; }
    void clear() { for (Place &place : places) { drop(place); place.length = 0; } rows = next = 0; confirmation = nullptr; }
    // An emptied place keeps its outfit until somebody else takes it.
    void stand(int32_t index, const void *user) {
        const void *id = base::id_of(user);
        if (index < 0 || index >= max_places || !id || places[index].is(id)) return;
        const int32_t length = at<int32_t>(id, base::text_length);
        drop(places[index]);
        places[index].length = length > 0 && length <= base::max_id ? length : 0;
        std::memcpy(places[index].id, static_cast<const char *>(id) + base::text_first, size_t(places[index].length) * 2);
        rows = 0;
    }
    void stand(const Cast &cast) { for (int32_t i = 0; i < cast.count; ++i) stand(i, cast.places[i]); }
    void keep(int32_t index, void *actor) {
        const uint32_t handle = Calls::retain(actor);
        if (!handle) return;
        drop(places[index]);
        places[index].actor = handle;
    }
    void *chosen(int32_t index, void *fallback) const {
        void *actor = index >= 0 && index < max_places && places[index].actor ? Calls::target(places[index].actor) : nullptr;
        return actor ? actor : fallback;
    }
    static bool twice(const Cast &cast, int32_t place) {
        for (int32_t i = 0; i < cast.count; ++i)
            if (i != place && base::same_text(base::id_of(cast.places[place]), base::id_of(cast.places[i]))) return true;
        return false;
    }
    // The costume sheet sorts its rows by character; the order in which they are made names the place later.
    void *row(const Cast &cast, const void *item, void *actor) {
        const int32_t place = at<int32_t>(item, base::row_place);
        if (base::free_place(cast) >= 0 || place < 0 || place >= cast.count || cast.places[place] != at<void *>(item, base::row_user)) return actor;
        stand(cast);
        if (rows >= cast.count) rows = 0;
        for (int32_t i = 0; i < rows; ++i) if (order[i] == place) rows = 0; // The sheet is made again.
        order[rows++] = place;
        return chosen(place, actor);
    }
    // The place that gets this outfit, or -1 when the original has to keep it for the character.
    int32_t change(const Cast &cast, const void *event, const void *character, void *actor) {
        const int32_t index = event && actor && at<void *>(event, base::event_new_actor) == actor ? at<int32_t>(event, 0) : -1;
        if (rows != cast.count || index < 0 || index >= rows) return -1;
        const int32_t place = order[index];
        if (!places[place].is(base::id_of(character)) || base::id_of(cast.places[place]) == nullptr
            || !places[place].is(base::id_of(cast.places[place]))) return -1;
        if (!twice(cast, place)) { drop(places[place]); return -1; }
        keep(place, actor);
        return place;
    }
    // The confirmation asks once for every place, in their order.
    void *confirm(const void *closure, const void *user, void *actor) {
        if (closure != confirmation || next >= count) { confirmation = closure; next = 0; }
        const int32_t place = next++;
        if (place >= max_places || !places[place].is(base::id_of(user))) return actor;
        bool edited = false;
        for (const Place &other : places) edited = edited || (other.actor && other.length == places[place].length
            && !std::memcmp(other.id, places[place].id, size_t(other.length) * 2));
        // On the way back the game remembers one outfit for the character: hold on to the untouched ones as well.
        if (edited && !places[place].actor) keep(place, actor);
        return chosen(place, actor);
    }
};
}
