// The guest tiles on a model of the original collection, tile and voice wait.
#include <atomic>
#include <cstddef>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <map>
#include <string>
#include <vector>
#include "../guest_tiles.hpp"

#define CHECK(condition) do { if (!(condition)) { std::printf("FAIL %d %s\n", __LINE__, #condition); std::exit(1); } } while (0)
namespace guests_model = idoly::presentation::guest_tiles;
using Method = const void;
using VoidMethod = void (*)(void *, Method *);
struct Vec2 { float x, y; };
struct Vec3 { float x, y, z; };

struct Text { char head[0x10]; int32_t length; char16_t letters[40]; };
struct Class { char head[0x138]; guests_model::Entry table[40]; };
struct User { Class *type; char rest[0x10]; Text *id; };
struct Collection { Class *type; std::map<std::string, User *> *rows; };
struct View { char head[0x40]; void *text; };
struct Tile { char head[0x20]; View *view; };
struct Character { char head[0x18]; Text *id; char rest[0x108]; Text *short_name; };
struct PanoramaTile { char head[0x38]; void *text; };
struct Array { char head[0x18]; uint64_t length; void *items[16]; };
struct Closure { char head[0x18]; void *voice; };
static_assert(offsetof(Class, table) == guests_model::vtable && sizeof(guests_model::Entry) == guests_model::vtable_entry);
static_assert(offsetof(User, id) == guests_model::character_id && offsetof(Character, id) == guests_model::character_id);
static_assert(offsetof(Character, short_name) == guests_model::character_short_name && offsetof(Tile, view) == guests_model::tile_view);
static_assert(offsetof(View, text) == guests_model::view_text && offsetof(Closure, voice) == guests_model::closure_voice);
static_assert(offsetof(PanoramaTile, text) == guests_model::panorama_text && offsetof(Array, length) == guests_model::array_length && offsetof(Array, items) == guests_model::array_first);
static_assert(offsetof(Text, length) == guests_model::text_length && offsetof(Text, letters) == guests_model::text_first);

Text *text(const char *value) {
    auto *made = new Text{};
    for (; value[made->length]; ++made->length) made->letters[made->length] = char16_t(value[made->length]);
    return made;
}
std::string plain(void *value) {
    std::string made;
    auto *from = static_cast<Text *>(value);
    for (int i = 0; from && i < from->length; ++i) made += char(from->letters[i]);
    return made;
}

// What the section takes from the bridge.
struct {
    void *string(const char *value) { sent = value; return text(value); }
    void *transform(void *object, Method *) { return object; }
    void *clone(void *, void *parent, bool, Method *) { CHECK(parent); ++clones; return &copy; }
    void *game_object(void *object, Method *) { return object; }
    void set_active(void *, bool on, Method *) { active = on; }
    void set_size(void *, const Vec2 *size, Method *) { width = size->x; }
    void set_position(void *, const Vec3 *at, Method *) { x = at->x; y = at->y; }
    void set_text(void *, void *value, Method *) { shown = plain(value); }
    void set_alpha(void *, float, Method *) {}
    void set_wrap(void *, bool, Method *) {}
    void set_auto_size(void *, bool, Method *) {}
    void set_size_min(void *, float, Method *) {}
    void set_size_max(void *, float, Method *) {}
    int clones = 0;
    bool active = false;
    std::string shown, sent;
    float width = 0, x = 0, y = 0;
    char copy = 0;
} phone_calls;
struct { bool ready() const { return true; } } phone_overlay;
std::vector<void *> handles{nullptr};
int living = 0;
uint32_t font_strong(void *object, bool) { ++living; handles.push_back(object); return uint32_t(handles.size() - 1); }
void *weak_get(uint32_t handle) { return handles[handle]; }
void weak_free(uint32_t handle) { CHECK(handles[handle]); handles[handle] = nullptr; --living; }
void *object_class(void *object) { return static_cast<Collection *>(object)->type; }
uintptr_t image_base = 0;
struct Weak { // The one of the bridge, without a collector.
    void *value = nullptr;
    void *get() const { return value; }
    void set(void *next) { value = next; }
};
void *mp4_array_new(void *type, uintptr_t length) { CHECK(type); auto *made = new Array{}; made->length = length; return made; }
int requests = 0;
bool answers = true;
bool exchange_http(const char *verb, const char *path, const void *, char *, size_t, char *, size_t, size_t) {
    CHECK(!std::strcmp(verb, "GET") && !std::strcmp(path, "/client/guest-tiles")); ++requests; return answers;
}
#ifdef IDOLY_DARWIN_BRIDGE
namespace pin { struct { uintptr_t rva = 0; } guest_collection_new, guest_user_character; }
#else
void *shadowhook_hook_func_addr(void *, void *, void **) { return nullptr; }
int shadowhook_unhook(void *) { return 0; }
#endif
#include "guest_tiles_hooks.inc"

// The original collection: a table by id. Each method checks that it got its own MethodInfo.
const char find_info = 0, try_info = 0, exists_info = 0, remove_info = 0, update_info = 0, clear_info = 0;
int updates = 0, clears = 0;
Collection *of(void *self) { return static_cast<Collection *>(self); }
void *find(void *self, void *id, Method *method) {
    CHECK(method == &find_info);
    const auto row = of(self)->rows->find(plain(id));
    return row == of(self)->rows->end() ? nullptr : row->second;
}
bool try_get(void *self, void *id, void **out, Method *method) { CHECK(method == &try_info); *out = find(self, id, &find_info); return *out; }
bool exists(void *self, void *id, Method *method) { CHECK(method == &exists_info); return find(self, id, &find_info); }
bool remove_user(void *self, void *user, Method *method) { CHECK(method == &remove_info); return of(self)->rows->erase(plain(static_cast<User *>(user)->id)); }
void after_update(void *, Method *method) { CHECK(method == &update_info); ++updates; }
void after_clear(void *, Method *method) { CHECK(method == &clear_info); ++clears; }

void *character_of(void *user, Method *) { return user; } // The model needs no master.

int main() {
    namespace g = guests_model;
    Class type{};
    type.table[g::slot_find] = {reinterpret_cast<void *>(find), &find_info};
    type.table[g::slot_try_get] = {reinterpret_cast<void *>(try_get), &try_info};
    type.table[g::slot_exists] = {reinterpret_cast<void *>(exists), &exists_info};
    type.table[g::slot_remove] = {reinterpret_cast<void *>(remove_user), &remove_info};
    type.table[g::slot_after_update] = {reinterpret_cast<void *>(after_update), &update_info};
    type.table[g::slot_after_clear] = {reinterpret_cast<void *>(after_clear), &clear_info};
    std::map<std::string, User *> rows;
    Collection owned{&type, &rows};
    guest_collection_original = [](void *, Method *) {};
    const Class untouched = type;
    // A table that does not name the original method is left alone.
    image_base = 1;
    guest_collection_hook(&owned, nullptr);
    CHECK(!std::memcmp(&type, &untouched, sizeof type));
#ifdef IDOLY_DARWIN_BRIDGE
    image_base = reinterpret_cast<uintptr_t>(after_update) + g::after_update_size;
#else
    image_base = reinterpret_cast<uintptr_t>(after_update) + g::after_update_size - g::collection_new.rva;
#endif
    guest_collection_hook(&owned, nullptr);
    guest_collection_hook(&owned, nullptr); // A second collection changes nothing more.
    for (size_t slot = 0; slot < 40; ++slot) {
        const bool changed = slot == g::slot_find || slot == g::slot_try_get || slot == g::slot_exists || slot == g::slot_after_update || slot == g::slot_after_clear;
        CHECK((type.table[slot].code != untouched.table[slot].code) == changed && type.table[slot].method == untouched.table[slot].method);
    }
    const auto call_find = [&](const char *id) { return reinterpret_cast<void *(*)(void *, void *, Method *)>(type.table[g::slot_find].code)(&owned, text(id), &find_info); };
    const auto call_try = [&](const char *id, void **out) { return reinterpret_cast<bool (*)(void *, void *, void **, Method *)>(type.table[g::slot_try_get].code)(&owned, text(id), out, &try_info); };
    const auto call_exists = [&](const char *id) { return reinterpret_cast<bool (*)(void *, void *, Method *)>(type.table[g::slot_exists].code)(&owned, text(id), &exists_info); };
    const auto update = [&] { reinterpret_cast<VoidMethod>(type.table[g::slot_after_update].code)(&owned, &update_info); };

    User kotono{&type, {}, text("char-ktn")}, satomi{&type, {}, text("char-guest-stm")}, kohei{&type, {}, text("char-guest-koh")};
    rows = {{"char-ktn", &kotono}, {"char-guest-stm", &satomi}, {"char-guest-koh", &kohei}};
    update();
    // Every list shows the idol alone; the guests are still found by their id.
    CHECK(rows.size() == 1 && rows.count("char-ktn") && updates == 1 && living == 2);
    void *out = nullptr;
    CHECK(call_find("char-ktn") == &kotono && call_find("char-guest-stm") == &satomi && call_find("char-guest-koh") == &kohei);
    CHECK(call_try("char-guest-stm", &out) && out == &satomi && call_exists("char-guest-koh") && !call_exists("char-guest-lmn"));
    CHECK(!call_find("char-guest-lmn") && !call_find("char-guest-stm2") && !call_find("char-guest") && !call_find("char-xxx") && !call_try("char-xxx", &out));
    // New clothes arrive as a new object of the same id.
    User dressed{&type, {}, text("char-guest-stm")};
    rows["char-guest-stm"] = &dressed;
    update();
    CHECK(rows.size() == 1 && call_find("char-guest-stm") == &dressed && living == 2);
    update(); // An update without them keeps them.
    CHECK(call_find("char-guest-stm") == &dressed && living == 2);

    // 360 LIVE: the owned characters, then the guests of the account.
    static Array *shown = nullptr;
    guest_panorama_list_original = [](void *, void *characters, Method *) -> void * { shown = static_cast<Array *>(characters); return nullptr; };
#ifdef IDOLY_DARWIN_BRIDGE
    pin::guest_user_character.rva = reinterpret_cast<uintptr_t>(character_of) - image_base;
#else
    image_base = reinterpret_cast<uintptr_t>(character_of) - g::user_character.rva;
#endif
    Array idols{}; idols.length = 2; idols.items[0] = &kotono; idols.items[1] = &owned;
    guest_panorama_list_hook(nullptr, &idols, nullptr);
    CHECK(shown != &idols && shown->length == 4 && shown->items[0] == &kotono && shown->items[1] == &owned
          && shown->items[2] == &dressed && shown->items[3] == &kohei);

    reinterpret_cast<VoidMethod>(type.table[g::slot_after_clear].code)(&owned, &clear_info); // Another account.
    guest_panorama_list_hook(nullptr, &idols, nullptr);
    CHECK(shown == &idols); // Without guests the original array.
    CHECK(clears == 1 && living == 0 && !call_find("char-guest-stm"));

    // The tile of a guest gets a name, that of an idol stays as it was.
    static int tiles = 0;
    guest_tile_original = [](void *, void *, bool numbered, uint32_t valid, Method *) { CHECK(numbered && valid == 0x101); ++tiles; };
    int label = 0;
    View view{}; view.text = &label;
    Tile tile{}; tile.view = &view;
    Character idol{}, guest{};
    idol.id = text("char-ktn"); idol.short_name = text("Kotono"); guest.id = text("char-guest-lmn"); guest.short_name = text("Lemon");
    guest_tile_hook(&tile, &idol, true, 0x101, nullptr);
    CHECK(tiles == 1 && !phone_calls.clones);
    guest_tile_hook(&tile, &guest, true, 0x101, nullptr);
    CHECK(tiles == 2 && phone_calls.clones == 1 && phone_calls.shown == "Lemon" && phone_calls.active);
    view.text = nullptr;
    guest_tile_hook(&tile, &guest, true, 0x101, nullptr);
    CHECK(tiles == 3 && phone_calls.clones == 1);

    // A tile of 360 LIVE is used again: the name follows the character and goes with an idol.
    guest_panorama_tile_original = [](void *, void *, int32_t index, bool disabled, Method *) { CHECK(index == (disabled ? 3 : -1)); };
    PanoramaTile again{}; again.text = &label;
    const int clones = phone_calls.clones;
    const auto set = [&](Character *who, bool chosen = true) { guest_panorama_tile_hook(&again, who, chosen ? 3 : -1, chosen, nullptr); };
    set(&idol);
    CHECK(phone_calls.clones == clones);
    set(&guest);
    CHECK(phone_calls.clones == clones + 1 && phone_calls.active && phone_calls.shown == "<align=center><color=#FFFFFF>Lemon");
    CHECK(phone_calls.x == 58 && phone_calls.y == -30 && phone_calls.width == 116); // The middle of the tile.
    set(&idol);
    CHECK(phone_calls.clones == clones + 1 && !phone_calls.active);
    guest.short_name = text("Lime");
    set(&guest);
    CHECK(phone_calls.clones == clones + 1 && phone_calls.active && phone_calls.shown == "<align=center><color=#FFFFFF>Lime");
    guest.short_name = new Text{{}, 2, {0xb808, 0x3042}}; // Korean and Japanese, still without a place.
    set(&guest, false);
    CHECK(phone_calls.sent == "<align=center><color=#1F2F7A>\xeb\xa0\x88\xe3\x81\x82");

    // A missing voice is not waited for, a voice is.
    static bool silent = false;
    guest_voice_original = [](void *, Method *) { return silent; };
    Closure closure{};
    guest_panorama_voice_original = guest_voice_original;
    CHECK(guest_voice_hook(&closure, nullptr) && guest_panorama_voice_hook(&closure, nullptr));
    closure.voice = &label;
    CHECK(!guest_voice_hook(&closure, nullptr) && !guest_panorama_voice_hook(&closure, nullptr));
    silent = true;
    CHECK(guest_voice_hook(&closure, nullptr));

    // The server hears of the hooks only when they are there, soon after a miss and then every few turns.
    announce_guest_tiles();
    CHECK(requests == 0);
    guest_tiles_installed.store(true);
    answers = false;
    announce_guest_tiles(); announce_guest_tiles();
    CHECK(requests == 2);
    answers = true;
    for (int i = 0; i < 12; ++i) announce_guest_tiles();
    CHECK(requests == 4);
    std::puts("PASS");
}
