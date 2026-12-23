// A model of the original selection screen with the layout the header reads.
#include "../same_idol_pick.hpp"
#include <cstddef>
#include <cstdio>
#include <cstdlib>
#include <initializer_list>

namespace pick = idoly::presentation::same_idol_pick;
#define CHECK(condition) do { if (!(condition)) { std::printf("FAIL %d %s\n", __LINE__, #condition); std::exit(1); } } while (0)

struct Text { char head[0x10]; int32_t length; char16_t letters[10]; };
struct Character { char head[0x18]; Text *id; };
struct Property { char head[0x10]; int32_t value; };
struct Model { char head[0x10]; Character *character; Property *index; };
struct Tile { char head[0x28]; Model *model; };
struct Array { char head[0x18]; uint64_t length; void *items[8]; };
struct List { char head[0x10]; Array *items; int32_t size; int32_t version; };
struct Collection { char head[0x10]; List *items; };
struct Entry { int32_t hash, next; void *key; Tile *tile; int64_t order; };
struct Entries { char head[0x18]; uint64_t length; Entry rows[4]; };
struct Dictionary { char head[0x18]; Entries *entries; int32_t count; };
struct Presenter { char head[0x38]; Dictionary *tiles; void *rows; Collection *cast; void *changed; int32_t places; };
struct Live { char head[0xb8]; Presenter *list; };
static_assert(offsetof(Text, length) == pick::text_length && offsetof(Text, letters) == pick::text_first);
static_assert(offsetof(Character, id) == pick::character_id && offsetof(Property, value) == pick::property_value);
static_assert(offsetof(Model, character) == pick::model_character && offsetof(Model, index) == pick::model_index);
static_assert(offsetof(Tile, model) == pick::tile_model && offsetof(Array, length) == pick::array_length);
static_assert(offsetof(Array, items) == pick::array_first && offsetof(List, items) == pick::list_items && offsetof(List, size) == pick::list_size);
static_assert(offsetof(Collection, items) == pick::collection_items && sizeof(Entry) == pick::entry_size && offsetof(Entry, tile) == pick::entry_tile);
static_assert(offsetof(Entries, rows) == pick::array_first && offsetof(Dictionary, entries) == pick::dictionary_entries);
static_assert(offsetof(Dictionary, count) == pick::dictionary_count && offsetof(Presenter, tiles) == pick::list_tiles);
static_assert(offsetof(Presenter, cast) == pick::list_cast && offsetof(Presenter, places) == pick::list_places && offsetof(Live, list) == pick::presenter_list);

struct Idol {
    Text id{}, owned_id{};
    Character master{}, owned{}; // the tile holds the master row, a place the row of the account
    Property index{};
    Model model{};
    Tile tile{};
    explicit Idol(const char *name) {
        for (Text *text : {&id, &owned_id}) for (text->length = 0; name[text->length]; ++text->length) text->letters[text->length] = char16_t(name[text->length]);
        master.id = &id; owned.id = &owned_id; index.value = -1; model.character = &master; model.index = &index; tile.model = &model;
    }
};
struct Screen {
    Idol mana{"char-mna"}, kotono{"char-ktn"}, suzu{"char-szk"};
    Array places{};
    List items{};
    Collection cast{};
    Entries entries{};
    Dictionary tiles{};
    Presenter list{};
    Live live{};
    int shown = 0; // calls of the original setter by the corrections
    explicit Screen(int count = 5) {
        places.length = 8; items.items = &places; items.size = count; cast.items = &items;
        entries.length = 4;
        entries.rows[0] = {1, -1, nullptr, &mana.tile, 0};
        entries.rows[1] = {-1, -1, nullptr, nullptr, 0}; // a removed entry
        entries.rows[2] = {2, -1, nullptr, &kotono.tile, 1};
        entries.rows[3] = {3, -1, nullptr, &suzu.tile, 2};
        tiles.entries = &entries; tiles.count = 4;
        list.tiles = &tiles; list.cast = &cast; list.places = count; live.list = &list;
    }
    Idol *idols[3] = {&mana, &kotono, &suzu};
    // PhotographyCharacterSelectListPresenter.OnClickCell
    void original_click(Idol &idol) {
        int32_t &index = idol.index.value;
        if (index >= 0) { places.items[index] = nullptr; index = -1; return; }
        for (int i = 0; i < items.size; ++i) if (!places.items[i]) { places.items[i] = &idol.owned; index = i; return; }
    }
    // PhotographyCharacterSelectListPresenter.ResetCell
    void original_reset(int32_t place) {
        for (Idol *idol : idols) if (idol->index.value == place) { places.items[place] = nullptr; idol->index.value = -1; return; }
    }
    void click(Idol &idol, bool adds) {
        int calls = 0;
        pick::click(&list, &idol.tile, adds, [&] { ++calls; original_click(idol); },
            [&](void *model, int32_t place) { ++shown; pick::put(static_cast<Model *>(model)->index, pick::property_value, place); });
        CHECK(calls == 1);
    }
    void reset(int32_t place, bool live_tab) {
        int calls = 0;
        pick::reset(&list, place, live_tab, [&] { ++calls; original_reset(place); },
            [&](void *model, int32_t rest) { ++shown; pick::put(static_cast<Model *>(model)->index, pick::property_value, rest); });
        CHECK(calls == 1);
    }
    bool stands(int32_t place, Idol *idol) const { return places.items[place] == (idol ? &idol->owned : nullptr); }
};

int main() {
    { // Off, or another tab: a second tap removes, as in the original.
        Screen screen;
        screen.click(screen.mana, false); screen.click(screen.mana, false);
        CHECK(screen.stands(0, nullptr) && screen.mana.index.value == -1 && !screen.shown);
    }
    { // On: every further tap adds while a place is free.
        Screen screen;
        screen.click(screen.mana, true); screen.click(screen.mana, true); screen.click(screen.kotono, true); screen.click(screen.mana, true);
        CHECK(screen.stands(0, &screen.mana) && screen.stands(1, &screen.mana) && screen.stands(2, &screen.kotono) && screen.stands(3, &screen.mana));
        CHECK(screen.mana.index.value == 3 && screen.kotono.index.value == 2 && pick::sheet_blocked(&screen.live));
        screen.click(screen.mana, true);
        CHECK(screen.stands(4, &screen.mana) && screen.mana.index.value == 4);
        // The cast is full: a tap removes the place the tile shows and the tile shows the one before.
        screen.click(screen.mana, true);
        CHECK(screen.stands(4, nullptr) && screen.mana.index.value == 3 && screen.shown == 1);
        // A place tap removes exactly that place, also an earlier one.
        screen.reset(0, true);
        CHECK(screen.stands(0, nullptr) && screen.stands(1, &screen.mana) && screen.stands(3, &screen.mana) && screen.mana.index.value == 3);
        screen.reset(3, true);
        CHECK(screen.stands(3, nullptr) && screen.mana.index.value == 1);
        screen.reset(2, true);
        CHECK(screen.stands(2, nullptr) && screen.kotono.index.value == -1 && screen.mana.index.value == 1);
        screen.reset(1, true);
        CHECK(screen.stands(1, nullptr) && screen.mana.index.value == -1 && !pick::sheet_blocked(&screen.live));
        screen.reset(1, true); // an empty place
        CHECK(screen.mana.index.value == -1);
    }
    { // Outside the live tab the place tap is the original, with its fault.
        Screen screen;
        screen.click(screen.suzu, true); screen.click(screen.suzu, true);
        const int shown = screen.shown;
        screen.reset(0, false);
        CHECK(screen.stands(0, &screen.suzu) && screen.suzu.index.value == 1 && screen.shown == shown);
    }
    { // One place only (the original replaces there), and a list that is not the expected one.
        Screen single(1);
        single.click(single.mana, true); single.click(single.mana, true);
        CHECK(single.stands(0, nullptr) && single.mana.index.value == -1);
        Screen odd;
        odd.list.places = 4; // does not match the cast
        pick::Cast cast;
        CHECK(!pick::cast_of(&odd.list, cast) && !pick::cast_of(nullptr, cast) && !pick::sheet_blocked(nullptr));
        odd.click(odd.mana, true); odd.click(odd.mana, true);
        CHECK(odd.stands(0, nullptr) && odd.mana.index.value == -1);
        odd.list.places = 5; odd.items.size = 6;
        CHECK(!pick::cast_of(&odd.list, cast));
    }
    { // The switch and the live tab.
        pick::Session session;
        Screen screen, other;
        static void *live_class, *other_class;
        const void *changed = &live_class; // the first word of an object is its class
        std::memcpy(screen.live.head, &changed, sizeof changed);
        bool mapped = true;
        int reads = 0;
        auto read = [&](const void *address, const void **out) { ++reads; if (mapped) std::memcpy(out, address, sizeof *out); return mapped; };
        CHECK(!session.live(&screen.list, read) && !session.adds(&screen.list, read) && !reads);
        session.enter(&screen.live);
        CHECK(session.live(&screen.list, read) && !session.adds(&screen.list, read) && !session.live(&other.list, read) && !session.live(nullptr, read));
        session.on.store(true);
        CHECK(session.adds(&screen.list, read) && !session.adds(&other.list, read));
        // The list arrives after the presenter was first seen.
        screen.live.list = nullptr;
        CHECK(!session.live(&screen.list, read));
        screen.live.list = &screen.list;
        CHECK(session.live(&screen.list, read));
        // Its memory now belongs to an object of another class, or is gone.
        changed = &other_class;
        std::memcpy(screen.live.head, &changed, sizeof changed);
        CHECK(!session.live(&screen.list, read));
        changed = &live_class;
        std::memcpy(screen.live.head, &changed, sizeof changed);
        mapped = false;
        CHECK(!session.live(&screen.list, read) && !session.adds(&screen.list, read));
        CHECK(pick::allowed("{\"enabled\":true}") && !pick::allowed("{\"enabled\":false}") && !pick::allowed("") && !pick::allowed(nullptr));
    }
    std::puts("PASS");
}
