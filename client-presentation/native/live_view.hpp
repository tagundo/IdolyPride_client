// SPDX-License-Identifier: AGPL-3.0-or-later
#pragma once
#ifndef IDOLY_DARWIN_BRIDGE
#include <cmath>
#include <cstddef>
#include <cstdint>
#include <cstring>
#endif

// How much of the stage the camera of a 3D live sees, as the viewer chose it:
// 100 is the camera work of the game, 120 sees 1.2 times as much in both
// directions, 80 sees 0.8 times as much. All four edges of the picture move by
// the same factor, so its proportions, a physical camera's film gate and the
// wider pictures of photography and exports stay as they are.
//
// The lens really has the chosen angle all the time: culling, reflections,
// lens flares and touches agree with the picture. Whoever asks the camera for
// its angle still hears the one that was last written, so neither the game nor
// the code of this library ever widens an angle twice.
//
// Nothing is hooked here; bridge.cpp calls this from hooks that it has anyway.
// tools/audit_live_view.py proves the functions below in both original clients.
namespace idoly_live_view {
constexpr int plain = 100, least = 10, most = 1000;

/** A function whose calls are told apart from everybody else's by where they come from. */
struct Pin { const char* name; uintptr_t rva; uint32_t size; unsigned char bytes[16]; };
#ifdef IDOLY_DARWIN_BRIDGE
inline constexpr Pin live_play{"Solis.Common.Live.SolisLivePlayerBase.Play", 0x6feed60u, 0x128u, {0xf6, 0x57, 0xbd, 0xa9, 0xf4, 0x4f, 0x01, 0xa9, 0xfd, 0x7b, 0x02, 0xa9, 0xfd, 0x83, 0x00, 0x91}};
inline constexpr Pin outline{"VL.VLOutline.UpdateOutlineParameter", 0x7bb2efcu, 0x134u, {0xe9, 0x23, 0xbc, 0x6d, 0xf6, 0x57, 0x01, 0xa9, 0xf4, 0x4f, 0x02, 0xa9, 0xfd, 0x7b, 0x03, 0xa9}};
#else
inline constexpr Pin live_play{"Solis.Common.Live.SolisLivePlayerBase.Play", 0x888de44u, 0x128u, {0xfe, 0x0f, 0x1d, 0xf8, 0xf6, 0x57, 0x01, 0xa9, 0xf4, 0x4f, 0x02, 0xa9, 0x34, 0xbf, 0x00, 0x90}};
inline constexpr Pin outline{"VL.VLOutline.UpdateOutlineParameter", 0x92297b8u, 0x100u, {0xe8, 0x0f, 0x1d, 0xfc, 0xfe, 0x57, 0x01, 0xa9, 0xf4, 0x4f, 0x02, 0xa9, 0xb5, 0x72, 0x00, 0xb0}};
#endif
inline bool present(const Pin& pin, uintptr_t image) {
    return image && ::memcmp(reinterpret_cast<const void*>(image + pin.rva), pin.bytes, sizeof(pin.bytes)) == 0;
}
/** ``back`` is where a call returns to, which lies behind its instruction. */
inline bool called_from(const Pin& pin, uintptr_t image, uintptr_t back) {
    return image && back > image + pin.rva && back <= image + pin.rva + pin.size;
}

/** The end of the server's answer about the live on screen: ``}``, or ``,"view":120}``. 0 for anything else. */
inline int parse(const char* at) {
    constexpr char field[] = ",\"view\":";
    if (!::strcmp(at, "}")) return plain;
    if (::strncmp(at, field, sizeof(field) - 1)) return 0;
    int value = 0;
    for (at += sizeof(field) - 1; *at >= '0' && *at <= '9' && value <= most; ++at) value = value * 10 + (*at - '0');
    return !::strcmp(at, "}") && value >= least && value <= most ? value : 0;
}

/** The angle that sees ``by`` times as much. Unity keeps angles below 179 degrees. */
inline float widened(float degrees, double by) {
    if (!(degrees > 0 && degrees < 179) || by == 1) return degrees;
    constexpr double half = 3.14159265358979323846 / 360;
    const double angle = __builtin_atan(__builtin_tan(degrees * half) * by) / half;
    return static_cast<float>(angle < .001 ? .001 : angle > 178.9 ? 178.9 : angle);
}

/** What the live on screen gets. An export keeps what it started with until its end. */
class Choice {
    float by_ = 1;
    bool held_ = false;
public:
    float frame(bool live, bool exporting, int percent) {
        if (!live) { by_ = 1; held_ = false; return by_; }
        if (!exporting || !held_) by_ = static_cast<float>(percent) / plain;
        held_ = exporting;
        return by_;
    }
};

/**
 * The cameras whose lens differs from what was written to them.
 *
 * ``Ref`` is a weak reference: get(true), set, clear. ``Host`` reaches the
 * camera itself (fov, set_fov, focal, set_focal, physical) and is told by
 * ``rescaled`` when everything that was measured of a camera changes its size.
 */
template<class Ref, class Host> class Lenses {
    struct Lens { Ref camera; float by = 1, fov = 0, fov_there = 0, focal = 0, focal_there = 0; };
    Lens lenses_[4];
    Lens* find(void* camera) {
        for (auto& lens : lenses_) if (lens.by != 1 && lens.camera.get(true) == camera) return camera ? &lens : nullptr;
        return nullptr;
    }
    /** ``lens`` sees ``by`` times as much from now on; the one that sees as much as written is forgotten. */
    void turn(Lens& lens, void* camera, float by) {
        const float ratio = by / lens.by;
        lens.by = by; lens.fov = lens.focal = 0;
        if (by == 1) lens.camera.clear();
        if (ratio != 1) Host::rescaled(camera, ratio);
    }
    Lens* held(void* camera, bool game_writes, float by) {
        auto* lens = find(camera);
        if (!game_writes) return lens;
        if (!lens && by != 1 && camera) {
            for (auto& free : lenses_) if (free.by == 1 || !free.camera.get(true)) { lens = &free; break; }
            if (!lens) return nullptr;
            lens->camera.set(camera); lens->by = 1;
        }
        if (lens && lens->by != by) turn(*lens, camera, by);
        return lens && lens->by != 1 ? lens : nullptr;
    }
public:
    /** ``game_writes``: the camera work of the game itself, which is what a live's own ``by`` is for. */
    void set_fov(void* camera, float value, bool game_writes, float by) {
        auto* lens = held(camera, game_writes, by);
        if (!lens) { Host::set_fov(camera, value); return; }
        Host::set_fov(camera, widened(value, lens->by));
        lens->fov = value > 0 && value < 179 ? value : 0; lens->fov_there = Host::fov(camera);
    }
    void set_focal(void* camera, float value, bool game_writes, float by) {
        auto* lens = held(camera, game_writes, by);
        if (!lens || !Host::physical(camera)) { Host::set_focal(camera, value); return; }
        Host::set_focal(camera, value / lens->by);
        lens->focal = value; lens->focal_there = Host::focal(camera);
    }
    float fov(void* camera) {
        const float there = Host::fov(camera);
        const auto* lens = find(camera);
        return !lens ? there : lens->fov > 0 && there == lens->fov_there ? lens->fov : widened(there, 1. / lens->by);
    }
    float focal(void* camera) {
        const float there = Host::focal(camera);
        const auto* lens = find(camera);
        return !lens || !Host::physical(camera) ? there : lens->focal > 0 && there == lens->focal_there ? lens->focal : there * lens->by;
    }
    /** ``value`` is what fov() tells of the camera; this is what the picture really shows. */
    float seen(void* camera, float value) { const auto* lens = find(camera); return lens ? widened(value, lens->by) : value; }
    /** Every frame: a new choice shows at once, and a camera that outlives its live gets its own lens back. */
    void settle(float by) {
        for (auto& lens : lenses_) {
            if (lens.by == 1) continue;
            void* camera = lens.camera.get(true);
            if (!camera) { lens.camera.clear(); lens = Lens{}; continue; }
            if (lens.by == by) continue;
            const bool physical = Host::physical(camera);
            const float value = physical ? focal(camera) : fov(camera);
            turn(lens, camera, by);
            if (physical) set_focal(camera, value, false, by); else set_fov(camera, value, false, by);
        }
    }
};
} // namespace idoly_live_view
