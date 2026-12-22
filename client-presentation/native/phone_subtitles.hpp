#pragma once
#ifndef IDOLY_DARWIN_BRIDGE
#include <cstddef>
#include <cstdint>
#include <cstdlib>
#include <cstring>
#endif
#include "presentation_math.hpp"

// Timed subtitles of the original phone call screen. The server prepares the
// catalog; the voice's own AudioSource supplies the position. Nothing is drawn
// without a matching line, so other languages keep the original screen.
namespace idoly::presentation::phone_subtitles {
using Method = const void;
inline constexpr size_t max_document = 1024*1024, max_clip = 96, max_text = 1024;

// Same grammar as src/idoly_local/phone_subtitles.py. Not thread safe: the
// bridge reads and replaces it under one mutex.
class Catalog {
    struct Clip { uint32_t name, first, count; };
    struct Cue { uint32_t milliseconds, text; };
    char *bytes_ = nullptr;
    Clip *clips_ = nullptr;
    Cue *cues_ = nullptr;
    uint32_t clip_count_ = 0, serial_ = 0;
    char revision_[17] = "0000000000000000";

    static bool number(const char *&at,uint32_t maximum,uint32_t &value) {
        const char *start=at; value=0;
        while (*at>='0' && *at<='9' && at-start<9) value=value*10+static_cast<uint32_t>(*at++-'0');
        return at!=start && (*start!='0' || at==start+1) && value<=maximum;
    }
    static bool skip(const char *&at,const char *text) {
        const size_t size=::strlen(text);
        if (::strncmp(at,text,size)) return false;
        at+=size;return true;
    }
    static bool name_byte(char c) { return (c>='a'&&c<='z')||(c>='0'&&c<='9')||c=='_'||c=='-'; }
    // Checks one line of UTF-8 text and turns U+000B into a line break.
    static bool line(char *&at) {
        const char *start=at;
        while (*at!='\n') {
            const auto c=static_cast<unsigned char>(*at);
            if (c=='\v') *at='\n';
            if ((c<32 && c!='\v') || c==127) return false;
            unsigned rest=c<0x80?0:c>=0xc2&&c<0xe0?1:(c&0xf0)==0xe0?2:c>=0xf0&&c<0xf5?3:4;
            if (rest==4) return false;
            const auto next=static_cast<unsigned char>(at[1]);
            if ((c==0xe0&&next<0xa0)||(c==0xed&&next>0x9f)||(c==0xf0&&next<0x90)||(c==0xf4&&next>0x8f)) return false;
            for (++at;rest;--rest,++at) if ((static_cast<unsigned char>(*at)&0xc0)!=0x80) return false;
        }
        const auto size=static_cast<size_t>(at-start);
        *at++=0;return size<=max_text;
    }
    void clear() { ::free(bytes_);::free(clips_);::free(cues_);bytes_=nullptr;clips_=nullptr;cues_=nullptr;clip_count_=0; }
    // The document ends with a line feed and is NUL terminated: every scan stops.
    bool parse(char *at,const char *end,uint32_t clips,uint32_t cues) {
        uint32_t clip=0,cue=0;
        while (at<end) {
            if (*at=='@') {
                const char *name=++at;
                while (name_byte(*at) && static_cast<size_t>(at-name)<=max_clip) ++at;
                const auto size=static_cast<size_t>(at-name);
                if (*at!='\n' || !size || size>max_clip || clip==clips) return false;
                *at++=0;
                if (clip && (!clips_[clip-1].count || ::strcmp(bytes_+clips_[clip-1].name,name)>=0)) return false;
                clips_[clip++]={static_cast<uint32_t>(name-bytes_),cue,0};
            } else {
                uint32_t milliseconds=0;const char *scan=at;
                if (!clip || cue==cues || !number(scan,86400000,milliseconds) || *scan!=' ') return false;
                Clip &owner=clips_[clip-1];
                if (owner.count && cues_[cue-1].milliseconds>=milliseconds) return false;
                at+=scan-at+1;
                cues_[cue++]={milliseconds,static_cast<uint32_t>(at-bytes_)};++owner.count;
                if (!line(at)) return false;
            }
        }
        if (clip!=clips || cue!=cues || (clip && !clips_[clip-1].count)) return false;
        clip_count_=clip;return true;
    }
    void swap(Catalog &other) {
        const Catalog value=other;
        other.bytes_=bytes_;other.clips_=clips_;other.cues_=cues_;other.clip_count_=clip_count_;
        bytes_=value.bytes_;clips_=value.clips_;cues_=value.cues_;clip_count_=value.clip_count_;
        ::memcpy(revision_,value.revision_,sizeof revision_);++serial_;
    }
    Catalog(const Catalog &) = default;
public:
    Catalog() = default;
    Catalog &operator=(const Catalog &) = delete;
    void release() { clear(); }
    const char *revision() const { return revision_; }
    // Loads a document into an empty catalog; the active one is not involved.
    bool load(const char *document,size_t size) {
        clear();
        if (!document || !size || size>max_document || document[size-1]!='\n') return false;
        bytes_=static_cast<char *>(::malloc(size+1));
        if (!bytes_) return false;
        ::memcpy(bytes_,document,size);bytes_[size]=0;
        const char *at=bytes_;uint32_t clips=0,cues=0;
        if (!skip(at,"IDOLY-PHONE-SUBTITLES 1 ")) return false;
        for (unsigned i=0;i<16;++i,++at) {
            if (!((*at>='0'&&*at<='9')||(*at>='a'&&*at<='f'))) return false;
            revision_[i]=*at;
        }
        if (*at++!=' ' || !number(at,4096,clips) || *at++!=' ' || !number(at,65535,cues) || *at++!='\n') return false;
        clips_=static_cast<Clip *>(::malloc((clips+1)*sizeof(Clip)));
        cues_=static_cast<Cue *>(::malloc((cues+1)*sizeof(Cue)));
        return clips_ && cues_ && parse(bytes_+(at-bytes_),bytes_+size,clips,cues);
    }
    // Takes over a loaded catalog and leaves the previous one in it. A known
    // revision changes nothing: the server then sends only its header.
    void take(Catalog &loaded) { if (::strcmp(revision_,loaded.revision_)) swap(loaded); }
    // Identity of the line at this position, or 0 before the first line and in a
    // pause (a line without text). It changes with the catalog.
    uint64_t find(const char *clip,double seconds,const char *&text) const {
        if (!(seconds>=0 && seconds<100000)) return 0;
        const auto position=static_cast<uint32_t>(seconds*1000+.5);
        uint32_t low=0,high=clip_count_;
        while (low<high) {
            const uint32_t middle=low+(high-low)/2;
            const int order=::strcmp(bytes_+clips_[middle].name,clip);
            if (order<0) low=middle+1;
            else if (order>0) high=middle;
            else {
                const Clip &found=clips_[middle];uint32_t index=0;
                while (index<found.count && cues_[found.first+index].milliseconds<=position) ++index;
                const char *found_text=index?bytes_+cues_[found.first+index-1].text:"";
                if (!*found_text) return 0;
                text=found_text;
                return (static_cast<uint64_t>(serial_)<<32)|(found.first+index);
            }
        }
        return 0;
    }
};

// Decides on every two-second tick whether to ask the server for the catalog.
// An older server refuses this request and records every refusal, so the wait
// then doubles up to about four minutes. No answer at all records nothing.
class Pace {
    static constexpr unsigned longest_ = 128;
    unsigned ticks_ = 1, left_ = 0;
public:
    bool due() { return left_==0 || --left_==0; }
    void done(bool refused) { left_=ticks_=!refused?1:ticks_<longest_?ticks_*2:longest_; }
};

struct Calls {
    uint32_t (*weak_new)(void *, bool) = nullptr;
    void *(*weak_get)(uint32_t) = nullptr;
    void (*weak_free)(uint32_t) = nullptr;
    bool (*alive)(void *, Method *) = nullptr;
    void *(*name)(void *, Method *) = nullptr;
    void *(*sound)(uint32_t, Method *) = nullptr;
    float (*time)(void *, Method *) = nullptr;
    void *(*transform)(void *, Method *) = nullptr;
    void *(*parent)(void *, Method *) = nullptr;
    void *(*clone)(void *, void *, bool, Method *) = nullptr;
    void *(*game_object)(void *, Method *) = nullptr;
    void (*set_active)(void *, bool, Method *) = nullptr;
    void (*set_size)(void *, const Vec2 *, Method *) = nullptr;
    void (*set_position)(void *, const Vec3 *, Method *) = nullptr;
    void (*set_text)(void *, void *, Method *) = nullptr;
    void (*set_alpha)(void *, float, Method *) = nullptr;
    void (*set_wrap)(void *, bool, Method *) = nullptr;
    void (*set_auto_size)(void *, bool, Method *) = nullptr;
    void (*set_size_min)(void *, float, Method *) = nullptr;
    void (*set_size_max)(void *, float, Method *) = nullptr;
    void *(*string)(const char *) = nullptr;
    void *(*replace)(void *, void *, void *, Method *) = nullptr;
    void *(*player_name)(void *) = nullptr;
    // Writes the text and returns true only when the line differs from *shown.
    bool (*line)(const char *, double, uint64_t *, char *) = nullptr;
};

// Game thread only. The original call always runs first; everything here may
// fail and then leaves the call without a subtitle.
class Overlay {
    // Original 6.1.1 fields, identical on Android and iOS (see profile.json).
    static constexpr size_t step_state_ = 0x0, step_closure_ = 0x28;
    static constexpr size_t closure_presenter_ = 0x10, closure_sound_ = 0x30;
    static constexpr size_t presenter_view_ = 0x30, presenter_clip_ = 0x68, presenter_talking_ = 0x70;
    static constexpr size_t view_talking_time_ = 0xc0, sound_clip_ = 0x20, sound_source_ = 0x28;
    // The canvas shows at least 1080x1920 units around the center. This box
    // lies between the idol icon (down to -150) and the call timer (from -310).
    static constexpr Vec2 size_{960,140};
    static constexpr Vec3 position_{0,-232,0};
    static constexpr float font_min_ = 30, font_max_ = 44;

    Calls api_{};
    uint32_t presenter_ = 0, label_ = 0, sound_ = 0;
    uint64_t shown_ = 0;
    bool styled_ = false;
    double seconds_ = 0;
    char clip_[max_clip+1]{};

    template<class T> static T field(void *object,size_t offset) {
        T value{};::memcpy(&value,static_cast<const char *>(object)+offset,sizeof value);return value;
    }
    void *live(uint32_t handle) const {
        void *value=handle?api_.weak_get(handle):nullptr;
        return value && api_.alive(value,nullptr)?value:nullptr;
    }
    void hold(uint32_t &handle,void *value) {
        if (handle) api_.weak_free(handle);
        handle=value?api_.weak_new(value,false):0;
    }
    bool copy_name(void *clip) {
        void *name=api_.name(clip,nullptr);
        const int32_t length=name?field<int32_t>(name,0x10):0;
        if (length<=0 || length>static_cast<int32_t>(max_clip)) return false;
        for (int32_t i=0;i<length;++i) {
            const auto unit=field<uint16_t>(name,0x14+2*static_cast<size_t>(i));
            if (!unit || unit>126) return false;
            clip_[i]=static_cast<char>(unit);
        }
        clip_[length]=0;return true;
    }
    void visible(void *label,bool value) {
        if (void *object=api_.game_object(label,nullptr)) api_.set_active(object,value,nullptr);
    }
    // A copy of the call timer keeps the game's own font, material and scaling.
    void *label(void *view) {
        void *copy=live(label_);
        if (!copy) {
            void *timer=field<void *>(view,view_talking_time_);
            if (!timer || !api_.alive(timer,nullptr)) return nullptr;
            void *transform=api_.transform(timer,nullptr);
            void *parent=transform?api_.parent(transform,nullptr):nullptr;
            copy=parent?api_.clone(timer,parent,false,nullptr):nullptr;
            if (!copy) return nullptr;
            styled_=false;hold(label_,copy);
        }
        if (!styled_) {
            void *transform=api_.transform(copy,nullptr);
            if (!transform) return nullptr;
            api_.set_size(transform,&size_,nullptr);api_.set_position(transform,&position_,nullptr);
            api_.set_wrap(copy,true,nullptr);
            api_.set_size_min(copy,font_min_,nullptr);api_.set_size_max(copy,font_max_,nullptr);
            api_.set_auto_size(copy,true,nullptr);
            api_.set_alpha(copy,1,nullptr); // The timer itself may still be fading in.
            styled_=true;
        }
        return copy;
    }
    void show(void *view,void *presenter,const char *text) {
        void *target=label(view);
        if (!target) { sound_=0;hide();return; }
        void *value=api_.string(text);
        if (::strstr(text,"{user}")) // The game replaces the same mark in its own texts.
            value=api_.replace(value,api_.string("{user}"),api_.player_name(presenter),nullptr);
        api_.set_text(target,value,nullptr);
        visible(target,true);
    }
    void hide() {
        shown_=0;
        if (void *target=live(label_)) visible(target,false);
    }
    void stop() { const bool showing=shown_!=0;sound_=0;if (showing) hide(); }
    void update(void *view) {
        void *presenter=live(presenter_);
        if (!presenter || field<void *>(presenter,presenter_view_)!=view
                || !field<bool>(presenter,presenter_talking_)) { stop();return; }
        void *sound=api_.sound(sound_,nullptr);
        void *source=sound && api_.alive(sound,nullptr)
            && field<void *>(sound,sound_clip_)==field<void *>(presenter,presenter_clip_)
            ?field<void *>(sound,sound_source_):nullptr;
        if (!source || !api_.alive(source,nullptr)) { stop();return; }
        // Calls have no seek or loop. A stopped source may report 0 before the
        // call screen ends, so the position never goes back.
        const double now=api_.time(source,nullptr);
        if (now>seconds_) seconds_=now;
        char text[max_text+1];
        if (!api_.line(clip_,seconds_,&shown_,text)) return;
        if (shown_) show(view,presenter,text);
        else hide();
    }
    template<class Work> void guarded(Work work) {
        try { work(); }
        catch (...) {
            sound_=0;
            try { hide(); } catch (...) {}
        }
    }
public:
    void configure(const Calls &api) { api_=api; }
    bool ready() const {
        return api_.weak_new && api_.weak_get && api_.weak_free && api_.alive && api_.name && api_.sound
            && api_.time && api_.transform && api_.parent && api_.clone && api_.game_object && api_.set_active
            && api_.set_size && api_.set_position && api_.set_text && api_.set_alpha && api_.set_wrap
            && api_.set_auto_size && api_.set_size_min && api_.set_size_max && api_.string && api_.replace
            && api_.player_name && api_.line;
    }
    // Before the original async step: only the second step plays the voice, and
    // it drops its reference to this object afterwards.
    void *before_step(void *step) const {
        return step && field<int32_t>(step,step_state_)==0?field<void *>(step,step_closure_):nullptr;
    }
    void after_step(void *closure) {
        if (!closure) return;
        guarded([&] {
            stop();
            const auto sound=field<uint32_t>(closure,closure_sound_); // 0 when the call was closed first.
            void *presenter=field<void *>(closure,closure_presenter_);
            if (!presenter || !api_.alive(presenter,nullptr)) return;
            void *clip=field<void *>(presenter,presenter_clip_);
            if (!clip || !api_.alive(clip,nullptr) || !copy_name(clip)) return;
            hold(presenter_,presenter);seconds_=0;sound_=sound;
        });
    }
    void after_frame(void *view) { if (sound_ && view) guarded([&] { update(view); }); }
    void after_finish() { if (sound_) guarded([&] { stop(); }); }
};
} // namespace idoly::presentation::phone_subtitles
