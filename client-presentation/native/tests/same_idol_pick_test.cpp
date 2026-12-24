// A model of the original selection screen with the layout the header reads.
#include <atomic>
#include <cstddef>
#include <cstdint>
#include <cstdio>
#include <cstring>
#include "../same_idol_pick.hpp"
#include "../guest_tiles.hpp"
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
struct Top { char head[0xf8]; Live *live, *schedule; };
static_assert(offsetof(Text, length) == pick::text_length && offsetof(Text, letters) == pick::text_first);
static_assert(offsetof(Character, id) == pick::character_id && offsetof(Property, value) == pick::property_value);
static_assert(offsetof(Model, character) == pick::model_character && offsetof(Model, index) == pick::model_index);
static_assert(offsetof(Tile, model) == pick::tile_model && offsetof(Array, length) == pick::array_length);
static_assert(offsetof(Array, items) == pick::array_first && offsetof(List, items) == pick::list_items && offsetof(List, size) == pick::list_size);
static_assert(offsetof(Collection, items) == pick::collection_items && sizeof(Entry) == pick::entry_size && offsetof(Entry, tile) == pick::entry_tile);
static_assert(offsetof(Entries, rows) == pick::array_first && offsetof(Dictionary, entries) == pick::dictionary_entries);
static_assert(offsetof(Dictionary, count) == pick::dictionary_count && offsetof(Presenter, tiles) == pick::list_tiles);
static_assert(offsetof(Presenter, cast) == pick::list_cast && offsetof(Presenter, places) == pick::list_places && offsetof(Live, list) == pick::presenter_list);
static_assert(offsetof(Top, live) == pick::screen_live_page);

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
    Top top{};
    int shown = 0; // calls of the original setter by the corrections
    explicit Screen(int count = 5) {
        places.length = 8; items.items = &places; items.size = count; cast.items = &items;
        entries.length = 4;
        entries.rows[0] = {1, -1, nullptr, &mana.tile, 0};
        entries.rows[1] = {-1, -1, nullptr, nullptr, 0}; // a removed entry
        entries.rows[2] = {2, -1, nullptr, &kotono.tile, 1};
        entries.rows[3] = {3, -1, nullptr, &suzu.tile, 2};
        tiles.entries = &entries; tiles.count = 4;
        list.tiles = &tiles; list.cast = &cast; list.places = count; live.list = &list; top.live = &live;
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
    // PhotographyCharacterSelectListPresenter.ResetCells
    void original_reset_all() {
        for (Idol *idol : idols) if (idol->index.value != -1) { places.items[idol->index.value] = nullptr; idol->index.value = -1; }
    }
    void reset_all() {
        int calls = 0;
        pick::reset_all(&list, [&] { ++calls; original_reset_all(); }, [&](int32_t place) { original_reset(place); },
            [&](void *model, int32_t rest) { ++shown; pick::put(static_cast<Model *>(model)->index, pick::property_value, rest); });
        CHECK(calls == 1);
    }
    bool empty() const {
        for (int i = 0; i < items.size; ++i) if (places.items[i]) return false;
        return mana.index.value == -1 && kotono.index.value == -1 && suzu.index.value == -1;
    }
    bool stands(int32_t place, Idol *idol) const { return places.items[place] == (idol ? &idol->owned : nullptr); }
};

#ifdef IDOLY_DARWIN_BRIDGE
// The hooks as the iOS library ships them, with the bridge around them modelled.
using Method = const void;
using VoidMethod = void (*)(void *, Method *);
namespace pin { struct Entry { uintptr_t rva; }; Entry same_idol_set_index; }
std::atomic<bool> ready{true};
uintptr_t image_base = 0;
bool game_thread = true, mapped = true;
const char *answer = nullptr;
int asked = 0;
bool game_call(bool) { return game_thread; }
bool exchange_http(const char *, const char *path, const char *, char *output, size_t capacity, char *, size_t, size_t) {
    ++asked;
    CHECK(!std::strcmp(path, "/client/same-idol-pick"));
    if (answer) std::snprintf(output, capacity, "%s", answer);
    return answer;
}
unsigned int mach_task_self_ = 77;
int vm_read_overwrite(unsigned int task, uintptr_t address, uintptr_t size, uintptr_t data, uintptr_t *copied) {
    CHECK(task == 77 && size == sizeof(void *));
    if (!mapped) return 1; // KERN_INVALID_ADDRESS
    std::memcpy(reinterpret_cast<void *>(data), reinterpret_cast<const void *>(address), size);
    *copied = size;
    return 0;
}
struct Weak {
    void *value=nullptr;
    void *get() const { return value; }
    void clear() { value=nullptr; }
    void set(void *object) { value=object; }
};
void *roots[8]{};
int retained=0;
uint32_t font_strong(void *actor,bool) {
    for(uint32_t i=1;i<8;++i) if(!roots[i]) { roots[i]=actor; ++retained; return i; }
    return 0;
}
void *weak_get(uint32_t handle) { CHECK(handle<8 && roots[handle]); return roots[handle]; }
void weak_free(uint32_t handle) { CHECK(weak_get(handle)); roots[handle]=nullptr; --retained; }
#include "same_idol_hooks.inc"
// Simulate the sorted sheet projection and the original synchronous Bind callback.
// A and B alternate. The two wardrobe rows for B are separated by all three As.
struct Song { char header[0xd8]; Array *cast; };
struct RowClosure { char header[0x18]; Song *owner; };
struct Indexed { char header[0x10]; Character *user; int32_t index; };
struct Confirm { char header[0x10]; Song *owner; };
struct Replacement { int32_t index; void *old_actor, *new_actor; };
static_assert(offsetof(Song,cast)==pick::song_cast && offsetof(RowClosure,owner)==pick::row_owner);
static_assert(offsetof(Indexed,user)==pick::row_user && offsetof(Indexed,index)==pick::row_place);
static_assert(offsetof(Confirm,owner)==pick::confirm_owner && offsetof(Replacement,new_actor)==pick::event_new_actor);
struct Look { int costume, hair; };
Look usual{1,10}, red{2,20}, blue{3,30}, blue_alt{3,31}, green{4,40};
struct Cell { Song *owner; Character *master; };
int shared_changes=0, thumbnails=0;
void outfits_test(Screen &screen) {
    same_idol_song_original=[](void *,void *,void *,Method *) { return SameIdolTask{}; };
    same_idol_row_original=[](void *,void *item,Method *) {
        return ActorPair{static_cast<Indexed *>(item)->user, &usual};
    };
    same_idol_actor_original=[](void *,void *,Method *) -> void * { return &usual; };
    same_idol_change_original=[](void *,void *,void *,Method *) { ++shared_changes; };
    same_idol_replace_original=[](void *self,void *event,Method *) {
        auto cell=static_cast<Cell *>(self);
        ++thumbnails;
        same_idol_change_hook(cell->owner,cell->master,static_cast<Replacement *>(event)->new_actor,nullptr);
    };
    auto &a=screen.kotono, &b=screen.mana;
    Array cast{{},5,{&a.owned,&b.owned,&a.owned,&b.owned,&a.owned}};
    Song song{{},&cast}, other{{},&cast};
    same_idol_song_hook(&song,nullptr,nullptr,nullptr);
    int order[]={3,1,0,2,4};
    auto open=[&](Look *const *expected) {
        RowClosure closure{{},&song};
        for(int place:order) {
            Indexed item{{},static_cast<Character *>(cast.items[place]),place};
            ActorPair pair=same_idol_row_hook(&closure,&item,nullptr);
            CHECK(pair.character==item.user && pair.actor==expected[place]);
        }
    };
    auto edit=[&](Song &owner,int index,Idol &idol,Look &look) {
        Cell cell{&owner,&idol.master};
        Replacement event{index,&usual,&look};
        same_idol_replace_hook(&cell,&event,nullptr);
        CHECK(!same_idol_outfits.replacement);
    };
    auto play=[&](Look *const *expected) {
        Confirm first{{},&song}, retry{{},&song};
        CHECK(same_idol_actor_hook(&first,cast.items[0],nullptr)==expected[0]);
        for(int run=0;run<2;++run)
            for(int i=0;i<5;++i) CHECK(same_idol_actor_hook(&retry,cast.items[i],nullptr)==expected[i]);
    };
    Look *original[]={&usual,&usual,&usual,&usual,&usual};
    open(original);
    edit(song,3,a,blue); edit(song,0,b,green); edit(song,2,a,red); edit(song,3,a,blue_alt);
    CHECK(shared_changes==0 && thumbnails==4);
    Look *dressed[]={&red,&usual,&blue_alt,&green,&usual};
    open(dressed); play(dressed);
    edit(other,2,a,green); edit(song,5,a,green); edit(song,1,a,green);
    same_idol_change_hook(&song,&a.master,&green,nullptr);
    CHECK(shared_changes==4);
    play(dressed);
    // Return from playback with a fresh cast and the game's collapsed fallback.
    same_idol_outfits.enter(nullptr);
    Idol restored_a("char-ktn"), restored_b("char-mna");
    Array restored{{},5,{&restored_a.owned,&restored_b.owned,&restored_a.owned,&restored_b.owned,&restored_a.owned}};
    Song returned{{},&restored};
    same_idol_song_hook(&returned,nullptr,nullptr,nullptr);
    RowClosure sheet{{},&returned};
    Confirm again{{},&returned};
    for (int place : order) {
        Indexed item{{},static_cast<Character *>(restored.items[place]),place};
        ActorPair pair=same_idol_outfits.row(&sheet,&item,{item.user,&green});
        CHECK(pair.actor==dressed[place]);
    }
    for (int i=0;i<5;++i)
        CHECK(same_idol_outfits.project(&again,restored.items[i],&green)==dressed[i]);
    CHECK(retained==5);
    same_idol_song_hook(&song,nullptr,nullptr,nullptr);
    open(dressed);
    same_idol_session.on.store(false);
    edit(song,2,a,green); play(original);
    CHECK(shared_changes==5);
    same_idol_session.on.store(true);
    cast.items[2]=&b.owned; // Same array, new occupant of a dressed place.
    play(original);
    CHECK(!retained);
    cast.items[2]=&a.owned;
    open(original); edit(song,3,a,blue);
    CHECK(retained==1);
    Array changed=cast;
    song.cast=&changed;
    open(original); play(original);
    CHECK(!retained);
    cast.items[3]=&a.owned; // B is now unique and retains ordinary saving.
    song.cast=&cast;
    open(original); edit(song,1,b,blue);
    CHECK(shared_changes==6);
    edit(song,2,a,blue);
    CHECK(retained==1);
    same_idol_song_hook(&other,nullptr,nullptr,nullptr);
    CHECK(!retained);
    play(original);
    same_idol_outfits.enter(nullptr);
}

Screen *shown;
int sheets = 0;
SameIdolTask original_live(void *self, void *first, void *second, Method *) { CHECK(self == &shown->top && first && second); return {first, 7}; }
void original_click(void *self, void *tile, Method *) {
    CHECK(self == &shown->list);
    for (Idol *idol : shown->idols) if (tile == &idol->tile) return shown->original_click(*idol);
    CHECK(false);
}
void original_reset(void *self, int32_t place, Method *) { CHECK(self == &shown->list); shown->original_reset(place); }
void original_reset_all(void *self, Method *) { CHECK(self == &shown->list); shown->original_reset_all(); }
void original_sheet_button(void *self, Method *) { CHECK(self == &shown->live); ++sheets; }
void original_set(void *model, int32_t place, Method *) { pick::put(static_cast<Model *>(model)->index, pick::property_value, place); }
void poll(int turns) { for (int i = 0; i < 5 * turns; ++i) poll_same_idol_pick(); }

int main() {
    Screen screen;
    static void *live_class;
    const void *type = &live_class;
    std::memcpy(screen.top.head, &type, sizeof type);
    shown = &screen;
    same_idol_live_original = original_live;
    same_idol_click_original = original_click;
    same_idol_reset_original = original_reset;
    same_idol_sheet_button_original = original_sheet_button;
    same_idol_reset_all_original = original_reset_all;
    pin::same_idol_set_index.rva = reinterpret_cast<uintptr_t>(original_set);
    auto tap = [&](Idol &idol) { same_idol_click_hook(&screen.list, &idol.tile, nullptr); };
    auto tap_place = [&](int32_t place) { same_idol_reset_hook(&screen.list, place, nullptr); };

    answer = "{\"enabled\":true}";
    poll(1);
    CHECK(!asked); // Not installed: the server is not even asked.
    same_idol_installed.store(true);
    int first = 0, second = 0;
    const SameIdolTask task = same_idol_live_hook(&screen.top, &first, &second, nullptr);
    CHECK(task.source == &first && task.token == 7);
    tap(screen.mana); tap(screen.mana);
    CHECK(screen.stands(0, nullptr) && screen.mana.index.value == -1); // Off until the server has answered.
    poll(1);
    CHECK(asked == 1);
    outfits_test(screen);
    // The start of the live tab alone made the screen known, before the sheet button is ever touched.
    tap(screen.mana); tap(screen.mana);
    CHECK(screen.stands(0, &screen.mana) && screen.stands(1, &screen.mana));
    tap_place(1); tap_place(0);
    CHECK(screen.stands(0, nullptr) && screen.stands(1, nullptr) && screen.mana.index.value == -1);
    // The switch goes off while she stands twice: her tile removes one place, and the other can still be removed.
    tap(screen.mana); tap(screen.kotono); tap(screen.mana); tap_place(1);
    CHECK(screen.stands(0, &screen.mana) && screen.stands(1, nullptr) && screen.stands(2, &screen.mana));
    same_idol_session.on.store(false);
    tap(screen.mana);
    CHECK(!screen.stands(0, &screen.mana) != !screen.stands(2, &screen.mana));
    tap_place(screen.stands(0, &screen.mana) ? 0 : 2);
    CHECK(screen.stands(0, nullptr) && screen.stands(2, nullptr) && screen.mana.index.value == -1);
    same_idol_session.on.store(true);
    tap(screen.mana); tap(screen.mana); tap(screen.kotono); tap(screen.mana);
    same_idol_reset_all_hook(&screen.list, nullptr);
    CHECK(screen.empty());
    tap(screen.mana); tap(screen.kotono);
    same_idol_sheet_button_hook(&screen.live, nullptr);
    CHECK(sheets == 1); // Different idols keep the sheet.
    tap(screen.mana); tap(screen.mana);
    CHECK(screen.stands(0, &screen.mana) && screen.stands(1, &screen.kotono) && screen.stands(2, &screen.mana) && screen.stands(3, &screen.mana));
    same_idol_sheet_button_hook(&screen.live, nullptr);
    CHECK(sheets == 1); // Equal idols: the tap does nothing.
    tap_place(0);
    CHECK(screen.stands(0, nullptr) && screen.stands(2, &screen.mana) && screen.mana.index.value == 3);
    tap_place(3);
    CHECK(screen.stands(3, nullptr) && screen.mana.index.value == 2);
    same_idol_sheet_button_hook(&screen.live, nullptr);
    CHECK(sheets == 2);
    // The remembered screen is gone, or another thread calls: a tap means what it always meant.
    mapped = false;
    tap(screen.mana);
    CHECK(screen.stands(2, nullptr) && screen.mana.index.value == -1);
    mapped = true; game_thread = false;
    tap(screen.kotono);
    CHECK(screen.stands(1, nullptr));
    game_thread = true;
    // One slow answer keeps the switch, a lasting silence and any other answer turn it off.
    answer = nullptr; poll(2);
    CHECK(same_idol_session.on.load());
    poll(1);
    CHECK(!same_idol_session.on.load());
    answer = "{\"enabled\":true}"; poll(1);
    CHECK(same_idol_session.on.load());
    answer = "{\"enabled\":false}"; poll(1);
    CHECK(!same_idol_session.on.load());
    std::puts("PASS");
}
#else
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
        CHECK(screen.mana.index.value == 3 && screen.kotono.index.value == 2 && pick::sheet_blocked(&screen.list));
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
        CHECK(screen.stands(1, nullptr) && screen.mana.index.value == -1 && !pick::sheet_blocked(&screen.list));
        screen.reset(1, true); // an empty place
        CHECK(screen.mana.index.value == -1);
    }
    { // Leaving the tab empties every place, also those that no tile shows.
        Screen screen;
        screen.click(screen.mana, true); screen.click(screen.mana, true); screen.click(screen.kotono, true);
        screen.click(screen.mana, true); screen.click(screen.kotono, true);
        screen.original_reset_all();
        CHECK(screen.stands(0, &screen.mana) && !screen.empty()); // The original alone leaves unseen idols.
        Screen again;
        again.click(again.mana, true); again.click(again.mana, true); again.click(again.kotono, true);
        again.click(again.mana, true); again.click(again.kotono, true);
        again.reset_all();
        CHECK(again.empty());
        Screen plain; // Without equal idols the original is alone.
        plain.click(plain.mana, true); plain.click(plain.kotono, true);
        plain.reset_all();
        CHECK(plain.empty() && plain.shown == 0);
        Screen nobody;
        nobody.reset_all();
        CHECK(nobody.empty() && nobody.shown == 0);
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
        std::memcpy(screen.top.head, &changed, sizeof changed);
        bool mapped = true;
        int reads = 0;
        auto read = [&](const void *address, const void **out) { ++reads; if (mapped) std::memcpy(out, address, sizeof *out); return mapped; };
        CHECK(!session.live(&screen.list, read) && !session.adds(&screen.list, read) && !reads);
        session.enter(&screen.top);
        CHECK(session.live(&screen.list, read) && !session.adds(&screen.list, read) && !session.live(&other.list, read) && !session.live(nullptr, read));
        session.on.store(true);
        CHECK(session.adds(&screen.list, read) && !session.adds(&other.list, read));
        // The page of the schedule tab has a list of the same class; the live page can also be missing.
        screen.top.schedule = &other.live;
        CHECK(!session.live(&other.list, read) && session.list(read) == &screen.list);
        screen.top.live = nullptr;
        CHECK(!session.live(&screen.list, read) && !session.list(read) && !pick::sheet_blocked(session.list(read)));
        screen.top.live = &screen.live;
        // The list arrives after the presenter was first seen.
        screen.live.list = nullptr;
        CHECK(!session.live(&screen.list, read));
        screen.live.list = &screen.list;
        CHECK(session.live(&screen.list, read));
        // Its memory now belongs to an object of another class, or is gone.
        changed = &other_class;
        std::memcpy(screen.top.head, &changed, sizeof changed);
        CHECK(!session.live(&screen.list, read));
        changed = &live_class;
        std::memcpy(screen.top.head, &changed, sizeof changed);
        mapped = false;
        CHECK(!session.live(&screen.list, read) && !session.adds(&screen.list, read));
        CHECK(pick::allowed("{\"enabled\":true}") && !pick::allowed("{\"enabled\":false}") && !pick::allowed("") && !pick::allowed(nullptr));
    }
    std::puts("PASS");
}
#endif
