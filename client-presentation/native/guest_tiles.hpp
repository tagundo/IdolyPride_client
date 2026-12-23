// The four guests as tiles of the photography screen (docs/guest-performers.md).
//
// The server gives each of them a Character, a CharacterGroup row and a
// UserCharacter, and the original screen does the rest. Three things remain:
//
//   owned list    every list of owned characters would show them too, so they
//                 are taken out of the collection and found by their id only
//   tile          they have no picture, so the tile gets a copy of its own text
//   start voice   the start of a song waits for the voice of one performer and
//                 fails without one; without one there is nothing to wait for
//   360 LIVE      its sheet lists the owned characters, so the four are added there
//
// UserDataCollectionBase`2 is generic and shared, so its methods are replaced in
// the virtual table of UserCharacterCollection alone, once the first one exists.
// tools/audit_guest_tiles.py proves entries, slots and offsets on both platforms.
#pragma once
#ifndef IDOLY_DARWIN_BRIDGE
#include <atomic>
#include <cstddef>
#include <cstdint>
#include <cstring>
#endif

namespace idoly::presentation::guest_tiles {
struct Pin { const char *name; uintptr_t rva; unsigned char bytes[16]; };
inline constexpr Pin collection_new{"Solis.Common.User.UserCharacterCollection..ctor", 0x466f8acu,
    {0xfe, 0x57, 0xbe, 0xa9, 0xf4, 0x4f, 0x01, 0xa9, 0x15, 0xcf, 0x02, 0xf0, 0x54, 0x94, 0x02, 0x90}};
inline constexpr Pin tile_new{"Solis.OutGame.PhotographyCharacterSelectListCellPresenter.Initialize", 0x59a0c9cu,
    {0xfe, 0x0f, 0x1c, 0xf8, 0xf8, 0x5f, 0x01, 0xa9, 0xf6, 0x57, 0x02, 0xa9, 0xf4, 0x4f, 0x03, 0xa9}};
inline constexpr Pin voice_wait{"Solis.OutGame.LivePhotographyScreenPresenter/<>c__DisplayClass18_0.<OnExecuteConfirmSheetAsync>b__4", 0x59b65fcu,
    {0xfe, 0x0f, 0x1f, 0xf8, 0x00, 0x0c, 0x40, 0xf9, 0xe0, 0x00, 0x00, 0xb4, 0xe1, 0x03, 0x1f, 0xaa}};
inline constexpr Pin panorama_list{"Solis.OutGame.PanoramaCharacterSelectListPresenter.ToItemModels", 0x5919640u,
    {0xfe, 0x0f, 0x1c, 0xf8, 0xf8, 0x5f, 0x01, 0xa9, 0xf6, 0x57, 0x02, 0xa9, 0xf4, 0x4f, 0x03, 0xa9}};
inline constexpr Pin panorama_tile{"Solis.OutGame.PanoramaCharacterThumbnailView.SetData", 0x5918f14u,
    {0xfe, 0x5f, 0xbd, 0xa9, 0xf6, 0x57, 0x01, 0xa9, 0xf4, 0x4f, 0x02, 0xa9, 0x37, 0x3a, 0x02, 0xf0}};
inline constexpr Pin panorama_voice{"Solis.OutGame.PanoramaMusicSelectScreenPresenter/<>c__DisplayClass17_0.<OnExecuteConfirmSheetAsync>b__4", 0x59236e4u,
    {0xfe, 0x0f, 0x1f, 0xf8, 0x00, 0x0c, 0x40, 0xf9, 0xe0, 0x00, 0x00, 0xb4, 0xe1, 0x03, 0x1f, 0xaa}};
// Called, not hooked.
inline constexpr Pin user_character{"Solis.Common.Proto.Transaction.UserCharacter.get_Character", 0x47a162cu,
    {0xfe, 0x4f, 0xbf, 0xa9, 0xf3, 0x03, 0x00, 0xaa, 0xe0, 0x03, 0x1f, 0xaa, 0xd3, 0xa8, 0x21, 0x94}};
inline constexpr const Pin *pins[] = {&collection_new, &tile_new, &voice_wait, &panorama_list, &panorama_tile, &panorama_voice, &user_character};

// Il2CppClass: the virtual table; an entry is the code and its MethodInfo.
inline constexpr size_t vtable = 0x138, vtable_entry = 0x10;
// Qua.UserDataManagement.UserDataCollectionBase`2, by the number of the slot.
inline constexpr size_t slot_remove = 23, slot_find = 25, slot_try_get = 27, slot_exists = 28, slot_after_update = 30, slot_after_clear = 32;
// OnAfterUpdate of the collection stands directly before its constructor. The table must still name it.
inline constexpr size_t after_update_size = 0xc;
inline constexpr size_t tile_view = 0x20, view_text = 0x40, panorama_text = 0x38;
inline constexpr size_t character_id = 0x18, character_short_name = 0x128;
inline constexpr size_t closure_voice = 0x18;
inline constexpr size_t text_length = 0x10, text_first = 0x14, array_length = 0x18, array_first = 0x20;

inline constexpr char prefix[] = "char-guest-";
inline constexpr const char *ids[] = {"char-guest-stm", "char-guest-lmn", "char-guest-lim", "char-guest-koh"};
inline constexpr int count = 4;

template <class T> inline T at(const void *object, size_t offset) {
    T value;
    std::memcpy(&value, static_cast<const char *>(object) + offset, sizeof value);
    return value;
}
inline bool starts(const void *text, const char *wanted, bool whole) {
    if (!text) return false;
    const int32_t length = at<int32_t>(text, text_length);
    int32_t i = 0;
    for (; wanted[i]; ++i) if (i >= length || at<char16_t>(text, text_first + 2 * static_cast<size_t>(i)) != static_cast<char16_t>(wanted[i])) return false;
    return !whole || i == length;
}
inline int guest_of(const void *id) {
    for (int i = 0; i < count; ++i) if (starts(id, ids[i], true)) return i;
    return -1;
}
inline bool is_guest(const void *character) { return character && starts(at<const void *>(character, character_id), prefix, false); }

struct Entry { void *code; const void *method; };
inline Entry *entry_of(void *type, size_t slot) { return reinterpret_cast<Entry *>(static_cast<char *>(type) + vtable + slot * vtable_entry); }

// The guests of the account, held apart from the collection.
template <class Calls> struct Aside {
    uint32_t held[count]{};
    void *get(int guest) const { return guest >= 0 && held[guest] ? Calls::target(held[guest]) : nullptr; }
    void clear() { for (auto &handle : held) { if (handle) Calls::release(handle); handle = 0; } }
    // After the original update: `find` and `remove` are those of the collection.
    template <class Find, class Remove> void collect(Find find, Remove remove) {
        for (int i = 0; i < count; ++i) {
            void *id = Calls::string(ids[i]);
            void *user = id ? find(id) : nullptr;
            const uint32_t handle = user ? Calls::retain(user) : 0;
            if (!handle) continue;
            if (held[i]) Calls::release(held[i]);
            held[i] = handle;
            remove(user);
        }
    }
};
}
