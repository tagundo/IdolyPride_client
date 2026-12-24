// A model of the original 360 LIVE sheet with the layout the header reads, and the hooks of the bridge on it.
#include <atomic>
#include <cstddef>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <initializer_list>
#include "../panorama_pick.hpp"

#define CHECK(condition) do { if (!(condition)) { std::printf("FAIL %d %s\n", __LINE__, #condition); std::exit(1); } } while (0)
using Method = const void;
using VoidMethod = void (*)(void *, Method *);
namespace same_idol = idoly::presentation::same_idol_pick;
same_idol::Session same_idol_session;
struct SameIdolTask { void *source; uint64_t token; };
struct ActorPair { void *character, *actor; };
struct { const void *replacement = nullptr; } same_idol_outfits;
bool active = true;
bool same_idol_enabled() { return active; }
bool same_idol_dressing() { return active && same_idol_session.on.load(); }
struct Weak { void *object = nullptr; void set(void *value) { object = value; } void *get() const { return object; } };
int roots = 0;
void *held[64]{};
uint32_t font_strong(void *object, bool) { for (uint32_t i = 1; i < 64; ++i) if (!held[i]) { held[i] = object; ++roots; return i; } return 0; }
void *weak_get(uint32_t handle) { return held[handle]; }
void weak_free(uint32_t handle) { CHECK(held[handle]); held[handle] = nullptr; --roots; }
void *object_class(void *object) { return *static_cast<void **>(object); }
#ifndef IDOLY_DARWIN_BRIDGE
uintptr_t image_base = 0;
void *shadowhook_hook_func_addr(void *, void *, void **) { return nullptr; }
void shadowhook_unhook(void *) {}
#endif
#include "panorama_hooks.inc"

struct Text { char head[0x10]; int32_t length; char16_t letters[10]; };
struct Person { char head[0x18]; Text *id; };
struct Tile { char head[0x10]; int32_t index; bool disabled; Person *character; };
struct Array { char head[0x18]; uint64_t length; void *items[8]; };
struct List { char head[0x10]; Array *items; int32_t size, version; };
struct Collection { char head[0x10]; List *items; };
struct Item { char head[0x10]; Array *tiles; };
struct Model { char head[0x10]; Item *item; };
struct Page { char head[0x30]; Model *model; };
struct Type { char head[0x358]; void (*draw)(void *, Method *); Method *draw_method; };
struct Presenter { Type *type; char head[0x28]; List *pages; char more[0x80]; Collection *cast; void *changed; int32_t places; };
struct Sheet { char head[0x38]; void *figures; Presenter *list; };
struct RowItem { char head[0x10]; void *user; int32_t place; };
struct Event { int32_t index; void *old_actor, *new_actor; };
namespace pano = idoly::presentation::panorama_pick;
static_assert(offsetof(Tile, index) == pano::tile_index && offsetof(Tile, character) == pano::tile_character);
static_assert(offsetof(Presenter, pages) == pano::list_pages && offsetof(Presenter, cast) == pano::list_cast && offsetof(Presenter, places) == pano::list_places);
static_assert(offsetof(Sheet, figures) == pano::sheet_figures && offsetof(Sheet, list) == pano::sheet_list && offsetof(Page, model) == pano::page_model);
static_assert(offsetof(Type, draw) == pano::list_draw && offsetof(Type, draw_method) == pano::list_draw_method);
static_assert(offsetof(Event, new_actor) == same_idol::event_new_actor && offsetof(RowItem, place) == same_idol::row_place);

struct Idol {
    Text id{}, owned_id{};
    Person master{}, owned{};
    Tile tile{};
    char preferred[8]{}; // the outfit that the game remembers for the character
    void *outfit = preferred;
    explicit Idol(const char *name) {
        for (Text *text : {&id, &owned_id}) for (text->length = 0; name[text->length]; ++text->length) text->letters[text->length] = char16_t(name[text->length]);
        master.id = &id; owned.id = &owned_id; tile.index = -1; tile.character = &master;
    }
};
int drawn = 0;
struct Screen {
    Idol mana{"char-mna"}, kotono{"char-ktn"}, suzu{"char-szk"};
    Idol *idols[3] = {&mana, &kotono, &suzu};
    Array places{}, pages_array{}, tiles[2]{};
    List items{}, pages{};
    Collection cast{};
    Item item[2]{};
    Model model[2]{};
    Page page[2]{};
    Type type{};
    Presenter list{};
    char figures[8]{};
    Sheet sheet{};
    void *dressed[8]{}; // what each figure wears
    explicit Screen(int count) {
        places.length = 8; items.items = &places; items.size = count; cast.items = &items;
        for (int i = 0; i < 2; ++i) { model[i].item = &item[i]; item[i].tiles = &tiles[i]; page[i].model = &model[i]; pages_array.items[i] = &page[i]; }
        tiles[0].length = 2; tiles[0].items[0] = &mana.tile; tiles[0].items[1] = &kotono.tile;
        tiles[1].length = 1; tiles[1].items[0] = &suzu.tile;
        pages_array.length = 4; pages.items = &pages_array; pages.size = 2;
        type.draw = [](void *, Method *method) { CHECK(method == reinterpret_cast<Method *>(0x77)); ++drawn; }; type.draw_method = reinterpret_cast<Method *>(0x77);
        list.type = &type; list.pages = &pages; list.cast = &cast; list.places = count;
        sheet.figures = figures; sheet.list = &list;
    }
    bool stands(std::initializer_list<Idol *> wanted) const {
        int i = 0;
        for (Idol *idol : wanted) if (places.items[i++] != (idol ? &idol->owned : nullptr)) return false;
        return i == items.size;
    }
};
Screen *now;
Idol *idol_of(void *user) { for (Idol *idol : now->idols) if (&idol->owned == user) return idol; return nullptr; }
void place(int32_t index, void *user) { // ReactiveCollection replace event, then the sheet's SetSDCharacterAsync
    now->places.items[index] = user;
    panorama_figure_hook(now->figures, index, user, user ? idol_of(user)->outfit : nullptr, nullptr, false, nullptr);
}
void wire() {
    panorama_open_original = [](void *, void *, Method *) {};
    panorama_click_original = [](void *, void *raw, Method *) { // OnClickCell
        Tile *tile = static_cast<Tile *>(raw);
        if (tile->index >= 0) { place(tile->index, nullptr); tile->index = -1; return; }
        for (int i = 0; i < now->items.size; ++i) if (!now->places.items[i])
            for (Idol *idol : now->idols) if (&idol->tile == tile) { place(i, &idol->owned); tile->index = i; return; }
    };
    panorama_reset_original = [](void *, int32_t index, Method *) { // ResetCell
        for (Idol *idol : now->idols) if (idol->tile.index == index) { place(index, nullptr); idol->tile.index = -1; }
    };
    panorama_reset_all_original = [](void *, Method *) { // ResetCells
        for (Idol *idol : now->idols) if (idol->tile.index != -1) { place(idol->tile.index, nullptr); idol->tile.index = -1; }
    };
    panorama_figure_original = [](void *self, int32_t index, void *user, void *actor, void *, bool, Method *) {
        if (self == now->figures) now->dressed[index] = user ? actor : nullptr;
        return SameIdolTask{};
    };
    panorama_row_original = [](void *, void *raw, Method *) { Idol *idol = idol_of(static_cast<RowItem *>(raw)->user); return ActorPair{&idol->master, idol->outfit}; };
    panorama_change_original = [](void *, void *character, void *actor, Method *) {
        for (Idol *idol : now->idols) if (&idol->master == character) idol->outfit = actor;
    };
    panorama_actor_original = [](void *, void *user, Method *) -> void * { return idol_of(user)->outfit; };
}
void open(Screen &screen) { now = &screen; panorama_open_hook(&screen.sheet, nullptr, nullptr); }
void tap(Idol &idol) { panorama_click_hook(&now->list, &idol.tile, nullptr); }
void leave(int32_t index) { panorama_reset_hook(&now->list, index, nullptr); }
// The rows of the costume sheet, sorted by character, then a new outfit in one of them.
struct Rows { void *actors[8]; int32_t place[8]; int count = 0; };
Rows rows() {
    Rows made;
    for (Idol *idol : now->idols) for (int i = 0; i < now->items.size; ++i) if (now->places.items[i] == &idol->owned) {
        RowItem item{}; item.user = &idol->owned; item.place = i;
        made.actors[made.count] = panorama_row_hook(&now->sheet, &item, nullptr).actor; made.place[made.count++] = i;
    }
    return made;
}
void dress(int row, Idol &idol, void *actor) {
    Event event{row, nullptr, actor};
    same_idol_outfits.replacement = &event;
    panorama_change_hook(&now->sheet, &idol.master, actor, nullptr);
    same_idol_outfits.replacement = nullptr;
}
void confirm(void **out, const void *closure) {
    for (int i = 0; i < now->items.size; ++i) out[i] = panorama_actor_hook(const_cast<void *>(closure), now->places.items[i], nullptr);
}

int main() {
    wire();
    char red[8], blue[8], green[8], first[8], second[8];
    { // Off: the original, which takes a chosen idol out again.
        Screen screen(3); open(screen);
        tap(screen.mana); tap(screen.mana);
        CHECK(screen.stands({nullptr, nullptr, nullptr}) && screen.mana.tile.index == -1 && roots == 0);
    }
    same_idol_session.on.store(true);
    { // Taps: she fills the free places; with a full cast the last tap of her tile removes one of her.
        Screen screen(3); open(screen);
        tap(screen.mana); tap(screen.kotono); tap(screen.mana);
        CHECK(screen.stands({&screen.mana, &screen.kotono, &screen.mana}) && screen.mana.tile.index == 2 && screen.kotono.tile.index == 1);
        tap(screen.suzu); // full: nothing happens
        CHECK(screen.stands({&screen.mana, &screen.kotono, &screen.mana}) && screen.suzu.tile.index == -1);
        drawn = 0; tap(screen.mana);
        CHECK(screen.stands({&screen.mana, &screen.kotono, nullptr}) && screen.mana.tile.index == 0 && drawn == 1);
        tap(screen.suzu);
        CHECK(screen.stands({&screen.mana, &screen.kotono, &screen.suzu}));
        tap(screen.suzu); tap(screen.mana);
        CHECK(screen.stands({&screen.mana, &screen.kotono, &screen.mana}));
        // A tap on a figure removes exactly that one, also when her tile shows the other place.
        leave(0);
        CHECK(screen.stands({nullptr, &screen.kotono, &screen.mana}) && screen.mana.tile.index == 2);
        leave(0); // an empty place
        tap(screen.mana); leave(2);
        CHECK(screen.stands({&screen.mana, &screen.kotono, nullptr}) && screen.mana.tile.index == 0);
        leave(1);
        CHECK(screen.stands({&screen.mana, nullptr, nullptr}) && screen.kotono.tile.index == -1);
        tap(screen.mana); tap(screen.mana);
        CHECK(screen.stands({&screen.mana, &screen.mana, &screen.mana}));
        panorama_reset_all_hook(&screen.list, nullptr);
        CHECK(screen.stands({nullptr, nullptr, nullptr}) && screen.mana.tile.index == -1);
        CHECK(roots == 0);
    }
    { // Outfits belong to a place, on the figures, in the sheet and in what is confirmed.
        Screen screen(4); open(screen);
        tap(screen.kotono); tap(screen.mana); tap(screen.suzu); tap(screen.mana);
        Rows made = rows(); // mana 1, mana 3, kotono 0, suzu 2
        CHECK(made.count == 4 && made.place[0] == 1 && made.place[1] == 3 && made.actors[1] == screen.mana.preferred);
        dress(1, screen.mana, red);
        CHECK(screen.dressed[3] == red && screen.dressed[1] == screen.mana.preferred && screen.mana.outfit == screen.mana.preferred && roots == 1);
        dress(2, screen.kotono, green); // she stands once: the original remembers it
        CHECK(screen.kotono.outfit == green && roots == 1);
        made = rows();
        CHECK(made.actors[0] == screen.mana.preferred && made.actors[1] == red && made.actors[2] == green);
        dress(0, screen.mana, blue);
        void *sent[8]{}; char closure[8];
        confirm(sent, closure);
        CHECK(sent[0] == green && sent[1] == blue && sent[2] == screen.suzu.preferred && sent[3] == red);
        confirm(sent, closure); // asked again in the same confirmation
        CHECK(sent[1] == blue && sent[3] == red);
        // Another person takes the place, and with it no outfit of the former one.
        leave(3); tap(screen.suzu); tap(screen.suzu);
        CHECK(screen.stands({&screen.kotono, &screen.mana, &screen.suzu, nullptr}) || screen.stands({&screen.kotono, &screen.mana, &screen.suzu, &screen.suzu}));
        if (!screen.places.items[3]) tap(screen.suzu);
        made = rows();
        CHECK(made.count == 4 && made.actors[0] == blue && screen.dressed[3] == screen.suzu.preferred);
        dress(0, screen.mana, red); // now she stands once and keeps one outfit for herself
        CHECK(screen.mana.outfit == red && rows().actors[0] == red);
        panorama_outfits.clear();
        CHECK(roots == 0);
    }
    { // Back from the stage the sheet is new and the game remembers one outfit for each character.
        Screen before(3); open(before);
        tap(before.mana); tap(before.mana); tap(before.mana);
        rows(); dress(1, before.mana, first);
        void *sent[8]{}; char closure[8];
        confirm(sent, closure);
        CHECK(sent[0] == before.mana.preferred && sent[1] == first && sent[2] == before.mana.preferred);
        Screen after(3); after.mana.outfit = second; // the last one that was sent
        open(after);
        for (int i = 0; i < 3; ++i) place(i, &after.mana.owned);
        after.mana.tile.index = 2;
        CHECK(after.dressed[0] == before.mana.preferred && after.dressed[1] == first && after.dressed[2] == before.mana.preferred);
        CHECK(rows().actors[1] == first);
        // The figures of another tab are not touched.
        char other[8]; panorama_figure_hook(other, 0, &after.kotono.owned, green, nullptr, false, nullptr);
        CHECK(panorama_outfits.places[0].is(&after.mana.id));
        // A song with another number of places keeps nothing for a new person.
        Screen five(5); open(five);
        tap(five.suzu); tap(five.suzu);
        CHECK(five.dressed[0] == five.suzu.preferred && five.dressed[1] == five.suzu.preferred);
        same_idol_session.on.store(false); open(five);
        CHECK(roots == 0);
        same_idol_session.on.store(true);
    }
    { // Anything unexpected is the original.
        Screen screen(3); open(screen);
        screen.list.places = 4; tap(screen.mana); tap(screen.mana);
        CHECK(screen.mana.tile.index == -1);
        screen.list.places = 3; tap(screen.mana); tap(screen.kotono); tap(screen.mana);
        rows();
        dress(7, screen.mana, red); // a row that was never made
        CHECK(screen.mana.outfit == red && roots == 0);
        active = false; tap(screen.mana);
        CHECK(screen.places.items[2] == nullptr && screen.places.items[0] != nullptr);
        active = true;
    }
#ifndef IDOLY_DARWIN_BRIDGE
    (void)&panorama_install;
#endif
    std::puts("PASS");
}
