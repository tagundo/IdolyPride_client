// The original call screen as plain memory with the pinned 6.1.1 field offsets.
#include "../phone_subtitles.hpp"
#include <cassert>
#include <cstdio>
#include <fstream>
#include <iostream>
#include <iterator>
#include <limits>
#include <string>
#include <vector>

namespace phone=idoly::presentation::phone_subtitles;
namespace {
using Method=const void;
struct Object { alignas(8) unsigned char bytes[0x100]{}; bool alive=true; };
template<class T> void put(Object &object,size_t offset,T value) { std::memcpy(object.bytes+offset,&value,sizeof value); }
struct Label { bool active=true,wrap=false,automatic=false; float alpha=0,low=0,high=0; idoly::presentation::Vec2 size; idoly::presentation::Vec3 position; std::string text="00:01"; };

Object step,voice,presenter,view,timer,sound,source,clip,other_clip,anchor,copy;
Label label;
std::string clip_name="sud_vo_phone_tel-a", player="민지";
uint32_t playing=7;          // The sound that GetSound knows about.
float audio_time=0;
int clones=0,fail_at=0,work=0; // fail_at: the n-th added game call throws.
phone::Catalog catalog;

void game() { if (fail_at && ++work==fail_at) throw 1; }
std::vector<void *> handles{nullptr};
uint32_t handle_new(void *value,bool) { handles.push_back(value);return static_cast<uint32_t>(handles.size()-1); }
void *handle_get(uint32_t value) { return handles[value]; }
void handle_free(uint32_t value) { handles[value]=nullptr; }
bool alive(void *value,Method *) { return static_cast<Object *>(value)->alive; }
struct ManagedString { alignas(8) unsigned char header[0x10]{};int32_t length=0;uint16_t units[128]{}; };
ManagedString managed_name;
void *object_name(void *value,Method *) {
    game();assert(value==&clip||value==&other_clip);
    static_assert(offsetof(ManagedString,units)==0x14);
    managed_name.length=static_cast<int32_t>(clip_name.size());
    for (size_t i=0;i<clip_name.size();++i) managed_name.units[i]=static_cast<unsigned char>(clip_name[i]);
    return &managed_name;
}
void *get_sound(uint32_t id,Method *) { game();return id==playing?&sound:nullptr; }
float get_time(void *value,Method *) { game();assert(value==&source);return audio_time; }
bool copy_transform=true;
void *transform(void *value,Method *) { game();return value==&copy && !copy_transform?nullptr:value; }
void *parent(void *value,Method *) { game();assert(value==&timer);return &anchor; }
void *clone(void *value,void *under,bool stays,Method *) { game();assert(value==&timer&&under==&anchor&&!stays);++clones;copy.alive=true;label=Label{};return &copy; }
void *game_object(void *value,Method *) { game();assert(value==&copy);return value; }
void set_active(void *value,bool active,Method *) { game();assert(value==&copy);label.active=active; }
void set_size(void *value,const idoly::presentation::Vec2 *size,Method *) { game();assert(value==&copy);label.size=*size; }
void set_position(void *value,const idoly::presentation::Vec3 *position,Method *) { game();assert(value==&copy);label.position=*position; }
void set_text(void *value,void *text,Method *) { game();assert(value==&copy);label.text=*static_cast<std::string *>(text); }
void set_alpha(void *,float value,Method *) { game();label.alpha=value; }
void set_wrap(void *,bool value,Method *) { game();label.wrap=value; }
void set_auto(void *,bool value,Method *) { game();label.automatic=value; }
void set_low(void *,float value,Method *) { game();label.low=value; }
void set_high(void *,float value,Method *) { game();label.high=value; }
std::vector<std::string *> pool;
void *string(const char *text) { game();pool.push_back(new std::string(text));return pool.back(); }
void *replace(void *text,void *from,void *to,Method *) {
    game();std::string value=*static_cast<std::string *>(text);const std::string &mark=*static_cast<std::string *>(from);
    for (size_t at;(at=value.find(mark))!=std::string::npos;) value.replace(at,mark.size(),to?*static_cast<std::string *>(to):"");
    pool.push_back(new std::string(value));return pool.back();
}
void *player_name(void *member) { game();assert(member==&presenter);return player.empty()?nullptr:&player; }
bool line(const char *name,double seconds,uint64_t *shown,char *output) {
    const char *text="";const uint64_t now=catalog.find(name,seconds,text);
    if (now==*shown) return false;
    *shown=now;std::strcpy(output,text);return true;
}
phone::Calls calls() {
    phone::Calls value;
    value.weak_new=handle_new;value.weak_get=handle_get;value.weak_free=handle_free;value.alive=alive;
    value.name=object_name;value.sound=get_sound;value.time=get_time;value.transform=transform;value.parent=parent;
    value.clone=clone;value.game_object=game_object;value.set_active=set_active;value.set_size=set_size;
    value.set_position=set_position;value.set_text=set_text;value.set_alpha=set_alpha;value.set_wrap=set_wrap;
    value.set_auto_size=set_auto;value.set_size_min=set_low;value.set_size_max=set_high;value.string=string;
    value.replace=replace;value.player_name=player_name;value.line=line;return value;
}
bool load(const std::string &text) {
    phone::Catalog next;const bool ok=next.load(text.data(),text.size());
    if (ok) catalog.take(next);
    next.release();return ok;
}
std::string document(const char *revision,const std::string &counts,const std::string &body) {
    return "IDOLY-PHONE-SUBTITLES 1 "+std::string(revision)+" "+counts+"\n"+body;
}
const std::string first=document("00000000000000a1","2 5",
    "@sud_vo_phone_tel-a\n0 {user} 씨!\n1500 둘째\v줄\n3000 \n4000 끝\n@sud_vo_phone_tel-b\n500 다른 통화\n");

// Each number of ticks between two requests, starting with the first tick.
void request_pace() {
    phone::Pace pace;
    const auto next=[&](bool refused) {
        unsigned ticks=1;while (!pace.due()) ++ticks;
        pace.done(refused);return ticks;
    };
    assert(next(false)==1 && next(false)==1 && next(true)==1);
    for (unsigned wait:{2u,4u,8u,16u,32u,64u,128u,128u}) assert(next(true)==wait);
    assert(next(false)==128 && next(true)==1 && next(true)==2 && next(false)==4 && next(false)==1);
}

// The original second async step: it plays the voice and drops its closure.
void talk(phone::Overlay &overlay,uint32_t id,Object &played) {
    put<int32_t>(step,0,0);put<void *>(step,0x28,&voice);
    put<void *>(voice,0x10,&presenter);put<uint32_t>(voice,0x30,0);
    put<bool>(presenter,0x70,true);put<void *>(presenter,0x68,&played);
    void *closure=overlay.before_step(&step);assert(closure==&voice);
    playing=id;put<uint32_t>(voice,0x30,id);put<void *>(sound,0x20,&played);put<void *>(step,0x28,nullptr);audio_time=0;
    overlay.after_step(closure);
}
void at(phone::Overlay &overlay,float seconds) { audio_time=seconds;overlay.after_frame(&view); }
bool shows(const char *text) { return label.active && label.text==text; }
bool hidden() { return !clones || !label.active; }
void reset() {
    clones=fail_at=work=0;label=Label{};clip_name="sud_vo_phone_tel-a";player="민지";handles.assign(1,nullptr);
    for (Object *object:{&presenter,&view,&timer,&sound,&source,&clip,&copy}) object->alive=true;
    put<void *>(presenter,0x30,&view);put<void *>(view,0xc0,&timer);put<void *>(sound,0x28,&source);
}

void catalog_rules() {
    assert(load(first) && std::string(catalog.revision())=="00000000000000a1");
    const char *text=nullptr;
    const uint64_t zero=catalog.find("sud_vo_phone_tel-a",0,text);assert(zero && std::string(text)=="{user} 씨!");
    assert(catalog.find("sud_vo_phone_tel-a",1.499,text)==zero);
    assert(catalog.find("sud_vo_phone_tel-a",1.5,text)!=zero && std::string(text)=="둘째\n줄");
    assert(catalog.find("sud_vo_phone_tel-a",9999,text) && std::string(text)=="끝");
    assert(!catalog.find("sud_vo_phone_tel-b",.4,text) && catalog.find("sud_vo_phone_tel-b",.5,text));
    assert(!catalog.find("sud_vo_phone_tel-a",-1,text) && !catalog.find("sud_vo_phone_tel-a",std::numeric_limits<double>::quiet_NaN(),text));
    assert(!catalog.find("sud_vo_phone_tel-c",1,text) && !catalog.find("",1,text));
    text="untouched"; // A line without text is a pause: nothing is said until the next line.
    assert(!catalog.find("sud_vo_phone_tel-a",3,text) && std::string(text)=="untouched");
    assert(!catalog.find("sud_vo_phone_tel-a",3.999,text) && catalog.find("sud_vo_phone_tel-a",4,text) && std::string(text)=="끝");
    // The reply for a known revision is only a header and keeps every line.
    assert(load(document("00000000000000a1","0 0","")) && catalog.find("sud_vo_phone_tel-a",0,text)==zero);
    const std::string clip="@sud_vo_phone_tel-a\n";
    for (const std::string &bad:{std::string(),first.substr(0,first.size()-1),first.substr(0,first.size()-3),
            "X"+first,document("00000000000000A1","0 0",""),document("00000000000000a2","1 0",clip),
            document("00000000000000a2","1 2",clip+"0 a\n"),document("00000000000000a2","2 1",clip+"0 a\n"),
            document("00000000000000a2","0 1","0 a\n"),document("00000000000000a2","1 2",clip+"5 a\n5 b\n"),
            document("00000000000000a2","1 1",clip+"00 a\n"),document("00000000000000a2","1 1",clip+"0\n"),
            document("00000000000000a2","1 1",clip+"86400001 a\n"),document("00000000000000a2","1 1",clip+"0 a\tb\n"),
            document("00000000000000a2","1 1",clip+"0 \xed\xa0\x80\n"),document("00000000000000a2","1 1",clip+"0 \xc0\xaf\n"),
            document("00000000000000a2","1 1",clip+"0 \xea\xb0\n"),document("00000000000000a2","1 1",clip+"0 "+std::string(1025,'a')+"\n"),
            document("00000000000000a2","1 1",clip+"0 a"+std::string(1,'\0')+"\n"),document("00000000000000a2","1 1","@Bad\n0 a\n"),
            document("00000000000000a2","2 2",clip+"0 a\n"+clip+"0 b\n"),document("00000000000000a2","4097 0",""),
            document("00000000000000a2","1 1","@"+std::string(97,'a')+"\n0 a\n")}) {
        assert(!load(bad));
        assert(std::string(catalog.revision())=="00000000000000a1" && catalog.find("sud_vo_phone_tel-a",0,text)==zero);
    }
    assert(load(document("00000000000000a2","1 1",clip+"0 "+std::string(1024,'a')+"\n")));
}

void one_call() {
    reset();assert(load(document("00000000000000b0","0 0","")) && load(first));
    phone::Overlay overlay;overlay.configure(calls());assert(overlay.ready());
    // The first async step only waits; it has no closure yet.
    put<int32_t>(step,0,-1);put<void *>(step,0x28,&voice);assert(!overlay.before_step(&step) && !overlay.before_step(nullptr));
    at(overlay,3);assert(!clones); // Ringing or another screen: no work at all.
    talk(overlay,7,clip);
    at(overlay,0);assert(shows("민지 씨!") && clones==1);
    assert(label.alpha==1 && label.wrap && label.automatic && label.low==30 && label.high==44);
    // Between the idol icon (-150) and the timer (-310); far above the button (-496).
    assert(label.position.x==0 && label.position.y+label.size.y/2<-150 && label.position.y-label.size.y/2>-310 && label.size.x<=1080);
    at(overlay,1.4f);assert(shows("민지 씨!"));
    at(overlay,1.6f);assert(shows("둘째\n줄"));
    // Paused audio (background): the same position keeps the same line.
    for (int i=0;i<5;++i) at(overlay,1.6f);
    assert(shows("둘째\n줄"));
    at(overlay,2.9f);assert(shows("둘째\n줄"));
    at(overlay,3.1f);assert(hidden());at(overlay,3.9f);assert(hidden()); // The player's turn to speak.
    at(overlay,4.2f);assert(shows("끝") && clones==1);
    at(overlay,0);assert(shows("끝")); // The stopped source reports 0 before the call ends.
    overlay.after_finish();assert(hidden());
    at(overlay,0);assert(hidden() && clones==1);
}

void close_and_reopen() {
    reset();phone::Overlay overlay;overlay.configure(calls());
    talk(overlay,7,clip);at(overlay,1.6f);assert(shows("둘째\n줄"));
    put<bool>(presenter,0x70,false);at(overlay,1.7f);assert(hidden());       // Close button.
    put<bool>(presenter,0x70,true);at(overlay,1.8f);assert(hidden());        // Next call, voice not started.
    clip_name="sud_vo_phone_tel-b";
    talk(overlay,8,other_clip);at(overlay,.1f);assert(hidden());             // Its first line comes later.
    at(overlay,.6f);assert(shows("다른 통화") && clones==1);
    // A second voice starts without any frame of the closed state in between.
    clip_name="sud_vo_phone_tel-a";talk(overlay,9,clip);assert(hidden());at(overlay,0);assert(shows("민지 씨!"));
    playing=10;at(overlay,.1f);assert(hidden());                            // The voice is gone from the player.
    playing=9;at(overlay,.2f);assert(hidden());
}

void unrelated_and_missing() {
    reset();phone::Overlay overlay;overlay.configure(calls());
    for (const char *name:{"sud_vo_phone_tel-none","sud_vo_live_a","",
            "sud_vo_phone_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"}) {
        clip_name=name;talk(overlay,7,clip);at(overlay,1);assert(!clones);
    }
    clip_name="sud_vo_phone_tel-a";
    talk(overlay,0,clip);at(overlay,1);assert(!clones);                       // Cancelled before the voice.
    talk(overlay,7,clip);put<void *>(sound,0x20,&other_clip);at(overlay,1);assert(!clones); // A reused player.
    talk(overlay,7,clip);presenter.alive=false;at(overlay,1);assert(!clones);presenter.alive=true;
    talk(overlay,7,clip);Object another;put<void *>(another,0xc0,&timer);overlay.after_frame(&another);assert(!clones);
    talk(overlay,7,clip);copy_transform=false;at(overlay,1);assert(clones==1 && hidden());copy_transform=true;clones=0;copy.alive=false;
    // Data can arrive, change language or disappear while a call runs.
    assert(load(document("00000000000000c0","0 0","")));
    talk(overlay,7,clip);at(overlay,2);assert(!clones);
    assert(load(first));at(overlay,2);assert(shows("둘째\n줄"));
    assert(load(document("00000000000000c0","0 0","")));at(overlay,2.1f);assert(hidden());
    assert(load(first));at(overlay,2.2f);assert(shows("둘째\n줄"));
    copy.alive=false;at(overlay,4);assert(clones==2 && shows("끝") && label.size.x==960); // The screen was rebuilt.
    assert(load(document("00000000000000c1","1 3","@sud_vo_phone_tel-a\n0 a\n1 b\n2 새 끝\n")));at(overlay,4.1f);assert(shows("새 끝"));
    assert(load(first));
    player="";talk(overlay,7,clip);at(overlay,0);assert(shows(" 씨!"));
}

// Whatever added call throws, nothing escapes, nothing stays on the screen, and
// the next call works again.
void every_failure() {
    int covered=0;
    for (int failure=1;failure<200;++failure) {
        reset();phone::Overlay overlay;overlay.configure(calls());
        fail_at=failure;
        talk(overlay,7,clip);at(overlay,0);at(overlay,1.6f);at(overlay,4.2f);overlay.after_finish();
        const bool reached=work>=failure;covered+=reached;fail_at=0;
        if (!reached) break;
        assert(hidden());
        talk(overlay,8,clip);at(overlay,1.6f);
        assert(shows("둘째\n줄") && label.alpha==1 && label.automatic && label.size.x==960);
        overlay.after_finish();assert(hidden());
    }
    assert(covered>30 && covered<199);
}
}

int main(int count,char **values) {
    if (count==2) { // A document from the server module: print every line back.
        std::ifstream input(values[1],std::ios::binary);
        const std::string text((std::istreambuf_iterator<char>(input)),std::istreambuf_iterator<char>());
        if (!load(text)) return 2;
        std::string clip;double seconds=0;
        for (std::string row;std::getline(std::cin,row);) {
            const size_t at=row.find(' ');clip=row.substr(0,at);seconds=std::stod(row.substr(at+1))/1000;
            const char *found="";catalog.find(clip.c_str(),seconds,found);
            for (const char *c=found;*c;++c) std::putchar(*c=='\n'?'\v':*c);
            std::putchar('\n');
        }
        return 0;
    }
    catalog_rules();request_pace();one_call();close_and_reopen();unrelated_and_missing();every_failure();
    catalog.release();for (auto *value:pool) delete value;
    std::puts("PASS");
}
