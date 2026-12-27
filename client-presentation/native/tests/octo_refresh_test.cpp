// The shipped requests and calls of a changed outfit mod, on a model of the game's list.
#include <atomic>
#include <cassert>
#include <climits>
#include <cstddef>
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <string>
#include <vector>
#include "../octo_refresh.hpp"

namespace octo_refresh = idoly::presentation::octo_refresh;
bool set_up=false,answers=true;
int32_t held=7;
int updates=0,requests=0,notes=0,failures=0;
std::string reply_text="{\"revision\":0}";
uintptr_t image_base;
void mp4_bootstrap_note(const char *stage,const char *,bool failed=false) { assert(!std::strcmp(stage,"octo_refresh"));++notes;failures+=failed; }
bool exchange_http(const char *method,const char *path,const char *body,char *output,size_t capacity,char *,size_t response_size,size_t limit) {
    assert(!std::strcmp(method,"GET") && !std::strcmp(path,"/client/mods/revision") && !body && limit<capacity && response_size>limit);
    ++requests;
    if (!answers || reply_text.size()>limit) return false;
    std::memcpy(output,reply_text.c_str(),reply_text.size()+1);return true;
}
#include "octo_refresh_part.inc"

bool game_is_set_up(const void *method) { assert(!method);return set_up; }
int32_t game_revision(const void *method) { assert(set_up && !method);return held; } // The original fails before that.
void game_update(void *done,bool reset,const void *method) { assert(!done && !reset && !method);++updates; }

int main() {
    using octo_refresh::parse;
    assert(parse("{\"revision\":12}")==12 && parse("{\"revision\":2147483647}")==INT32_MAX);
    for (const char *bad : {"","{}","{\"revision\":}","{\"revision\":2147483648}","{\"revision\":99999999999999999999}","{\"revision\":-1}","{\"revision\":1} ","{\"revision\": 1}","{\"error\":\"x\"}"}) assert(parse(bad)==0);
    assert(parse(nullptr)==0);

    // Another client: no request and no call.
    size_t end=0;
    for (const auto *pin : octo_refresh::pins) if (pin->rva+16>end) end=pin->rva+16;
    std::vector<unsigned char> image(end);
    image_base=reinterpret_cast<uintptr_t>(image.data());
    prepare_list_refresh();poll_mod_revision();list_refresh.frame(1,false);
    assert(notes==1 && failures==1 && !requests && !updates);
    for (const auto *pin : octo_refresh::pins) std::memcpy(image.data()+pin->rva,pin->bytes,16);
    prepare_list_refresh();
    assert(notes==2 && failures==1 && list_refresh_ready.load());

    // The calls themselves go to functions of this model instead of the pinned bytes.
    struct Open { bool (*a)(const void *);int32_t (*b)(const void *);void (*c)(void *,bool,const void *); } calls{game_is_set_up,game_revision,game_update};
    static_assert(sizeof(Open)==3*sizeof(void *));
    std::memcpy(static_cast<void *>(&list_refresh),&calls,sizeof calls);
    const auto ask=[](const char *text) { reply_text=text;poll_mod_revision(); };
    ask("{\"revision\":0}");list_refresh.frame(1,false);assert(!updates);         // Nothing has changed.
    ask("{\"revision\":8}");list_refresh.frame(2,false);assert(!updates);         // The game has not set up its list.
    set_up=true;list_refresh.frame(3,true);assert(!updates);                       // An export goes on undisturbed.
    list_refresh.frame(4,false);assert(updates==1);
    list_refresh.frame(5,false);list_refresh.frame(13.9,false);assert(updates==1); // One request at a time.
    list_refresh.frame(14,false);assert(updates==2);                               // It got no answer: once more.
    held=8;list_refresh.frame(30,false);assert(updates==2);                        // The game holds the list now.
    answers=false;ask("{\"revision\":9}");list_refresh.frame(40,false);assert(updates==2);
    answers=true;ask("{\"revision\":9}");list_refresh.frame(41,false);assert(updates==3);
    ask("{\"revision\":0}");list_refresh.frame(60,false);assert(updates==3);
    std::puts("PASS");
}
