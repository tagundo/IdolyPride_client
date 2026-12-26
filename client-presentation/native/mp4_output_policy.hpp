// SPDX-License-Identifier: AGPL-3.0-or-later
#pragma once
// Exact original-renderer output dimensions and codec recommendations.
// Requested aspect ratios are rendered as 3D with expanded camera framing.
#ifndef IDOLY_DARWIN_BRIDGE
#include <stddef.h>
#include <stdint.h>
#include <string.h>
#endif

namespace idoly_mp4_output {
// Up to 8K in either orientation (7680x4320). The device encoder decides
// whether it accepts a size; the renderer and readback have no smaller cap.
constexpr uint32_t maximum_dimension=8192;
inline bool supported_fps(uint32_t fps) { return fps==30||fps==60||fps==120; }
// 30 fps retains the original 60 Hz simulation and samples every other tick.
// 120 fps advances the owned original loop at 120 Hz, one distinct step per frame.
inline uint32_t simulation_hz(uint32_t fps) { return !supported_fps(fps)?0:fps==120?120:60; }
inline bool source_dimensions(uint32_t width,uint32_t height) {
    return width>=16&&height>=16&&width<=maximum_dimension&&height<=maximum_dimension;
}
inline bool dimensions(uint32_t width,uint32_t height) {
    return source_dimensions(width,height)&&!(width&1)&&!(height&1);
}
inline bool requested_dimensions(uint32_t width,uint32_t height) {
    return (!width&&!height)||dimensions(width,height);
}
inline bool bitrate(uint32_t value) { return !value||(value>=100000&&value<=200000000); }
inline uint32_t recommended_bitrate(uint32_t width,uint32_t height,uint32_t fps,uint32_t codec) {
    if(!dimensions(width,height)||!supported_fps(fps)||(codec!=1&&codec!=2))return 0;
    // Elichika's bits/pixel/frame factors (.14 H.264, .09 HEVC), rounded
    // half-up to 0.01 Mbps so the displayed and encoded recommendation agree.
    const uint64_t numerator=static_cast<uint64_t>(width)*height*fps*(codec==1?14:9);
    uint64_t value=((numerator+500000)/1000000)*10000;
    if(value<250000)value=250000;
    if(value>200000000)value=200000000;
    return static_cast<uint32_t>(value);
}
inline uint32_t resolved_bitrate(uint32_t requested,uint32_t width,uint32_t height,uint32_t fps,uint32_t codec) {
    return !bitrate(requested)?0:requested?requested:recommended_bitrate(width,height,fps,codec);
}
// A queued "current" job may meet its Add-time size turned by the window
// (the scene reload rotates it). Any other size is a different render
// target and still fails.
inline bool same_current_geometry(uint32_t expected_width,uint32_t expected_height,uint32_t width,uint32_t height) {
    return (expected_width==width&&expected_height==height)||(expected_width==height&&expected_height==width);
}
// The original renderer must produce exactly these pixels. There is no
// letterbox, crop, stretch, or image-resampling fallback.
inline bool resolved_dimensions(uint32_t source_width,uint32_t source_height,uint32_t requested_width,uint32_t requested_height,uint32_t& width,uint32_t& height) {
    if(!source_dimensions(source_width,source_height)||!requested_dimensions(requested_width,requested_height))return false;
    width=requested_width?requested_width:source_width&~1U;
    height=requested_height?requested_height:source_height&~1U;
    return dimensions(width,height);
}
// How long the pictures still to come take, from those of the last minute:
// the scenes of a song differ, and so does a phone that has become warm.
class RemainingTime {
public:
    void reset(){*this=RemainingTime{};}
    // Milliseconds, or 0 while too little has been seen to tell.
    uint64_t observe(uint64_t now,uint64_t frames,uint64_t total){
        if(count_&&(now<at(count_-1).at||frames<at(count_-1).frames))reset();
        if(!count_||now-at(count_-1).at>=interval){
            if(count_==marks){first_=(first_+1)%marks;--count_;}
            ++count_;at(count_-1)={now,frames};
        }
        const uint64_t time=now-at(0).at,seen=frames-at(0).frames;
        return time<least||seen<8||frames>=total?0:(total-frames)*time/seen;
    }
private:
    struct Mark{uint64_t at=0,frames=0;};
    static constexpr size_t marks=30;
    static constexpr uint64_t interval=2000,least=5000;
    Mark& at(size_t index){return ring_[(first_+index)%marks];}
    Mark ring_[marks]{};size_t first_=0,count_=0;
};
} // namespace idoly_mp4_output
