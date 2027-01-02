// SPDX-License-Identifier: AGPL-3.0-or-later
#pragma once
#ifndef IDOLY_DARWIN_BRIDGE
#include <atomic>
#include <cstddef>
#include <cstdint>
#include <cstdlib>
#include <cstring>
#endif

// The game's sway solver (ActorSwing: ribbons, skirts, hair, flesh) moves by
// one fixed step of 1/60 s in every evaluation, whatever the frame took. At
// 120 frames per second everything sways twice as fast. Here an evaluation
// stands for ``q`` sixtieths: its rows get the numbers of a shorter step right
// before the original solver runs, and their own numbers back right after it.
// The solver itself stays as it is, and a step of 1 changes nothing at all.
//
// A whole step of the solver, for the end of one piece (P is its constant):
//     speed = P * (spring * speed + (1 - damping)^2 * (home - place) + forces)
//     place = place + speed
// The steps of q that give the same movement have the whole step's two
// eigenvalues to the power of q. ``speed`` is a distance per step, so between
// evaluations the rows always keep it as a whole step's.
//
// Nothing is hooked here; bridge.cpp calls this from its two existing hooks of
// the solver. tools/audit_actor_swing_step.py proves the offsets and the four
// functions of the original clients.
namespace idoly_actor_swing {
constexpr double whole_pull = .01667 * 40.;
constexpr int32_t max_rows = 8192;
struct Vector { float x = 0, y = 0, z = 0; };
/** In place of a row's numbers: its spring, its damping, and the share of every force. */
struct Step { float spring = 0, damping = 0, share = 1; };

inline Step shorter(double damping, double spring, double q) {
    const double keep = whole_pull * (spring > 0 ? spring : 0), pull = whole_pull * (1 - damping) * (1 - damping);
    const double kept = keep > 0 ? __builtin_pow(keep, q) : 0;
    double part = 0;
    if (pull > 1e-5) {
        // Both eigenvalues: their product is ``keep``, their sum is this.
        const double sum = 1 - pull + keep, apart = sum * sum / 4 - keep;
        double after = 0;
        if (apart >= 0) {
            const double large = sum / 2 + __builtin_sqrt(apart), small = large > 0 ? keep / large : 0;
            after = __builtin_pow(large, q) + (small > 0 ? __builtin_pow(small, q) : 0);
        } else after = 2 * __builtin_sqrt(kept) * __builtin_cos(q * __builtin_acos(sum / 2 / __builtin_sqrt(keep)));
        part = (1 + kept - after) / pull;
    } else part = keep < .9999 ? q * (1 - kept) / (1 - keep) : q * q; // Nothing pulls it home.
    return {static_cast<float>(kept / whole_pull), static_cast<float>(1 - __builtin_sqrt(pull * part / whole_pull)), static_cast<float>(part)};
}

/** Where the game's job and its rows keep what a step needs. */
struct Layout {
    size_t swinging = 0x28, flesh = 0x48, up_keys = 0x78, side_keys = 0x88;
    size_t row = 0x338, above = 0x78, below = 0x7c, home = 0xd8, place = 0xbc, speed = 0xf4, numbers = 0x124, wind = 0x304, warm = 0x328;
    size_t flesh_row = 0x13c, flesh_speeds[2] = {0x48, 0xc0}, flesh_numbers = 0x108, flesh_warm = 0x138;
};
inline constexpr Layout layout{};

template<class T> inline T at(const uint8_t* base, size_t offset) { T value; ::memcpy(&value, base + offset, sizeof(T)); return value; }
template<class T> inline void put(uint8_t* base, size_t offset, const T& value) { ::memcpy(base + offset, &value, sizeof(T)); }
/** The rows of one of the job's lists; none if its head makes no sense. */
inline uint8_t* rows(const uint8_t* job, size_t offset, int32_t& count) {
    count = 0; const auto* head = at<const uint8_t*>(job, offset); if (!head) return nullptr;
    auto* data = at<uint8_t*>(head, 0); const auto length = at<int32_t>(head, 8), capacity = at<int32_t>(head, 12);
    if (!data || length <= 0 || capacity < length || length > max_rows) return nullptr;
    count = length; return data;
}
inline Vector scaled(Vector value, float by) { return {value.x * by, value.y * by, value.z * by}; }

struct Numbers { float damping, stiffness, spring, mass; };
struct Swinging { uint8_t* row; uint8_t* end; Numbers numbers; uint8_t wind; };
struct Key { float time, value, in, out, in_weight, out_weight; };

/** What ``evaluate`` changed. The rows get their own numbers back however the solver ends. */
struct Changes {
    static constexpr size_t few = 192, bodies = 4, keys = 32;
    struct Flesh { uint8_t* row; float numbers[3]; };
    uint8_t* job; float q; Swinging nearby[few]; Swinging* swinging = nearby; size_t swinging_count = 0; Flesh flesh[bodies]; size_t flesh_count = 0;
    Key copies[2][keys]; uint8_t* curves[2]{};
    Changes(uint8_t* of, float step) : job(of), q(step) {}
    Changes(const Changes&) = delete; Changes& operator=(const Changes&) = delete;
    bool room(int32_t rows) {
        if (static_cast<size_t>(rows) > few) swinging = static_cast<Swinging*>(::malloc(sizeof(Swinging) * static_cast<size_t>(rows)));
        return swinging != nullptr;
    }
    ~Changes() {
        if (curves[0]) put(job, layout.up_keys, curves[0]);
        if (curves[1]) put(job, layout.side_keys, curves[1]);
        for (size_t i = 0; i < flesh_count; ++i) {
            ::memcpy(flesh[i].row + layout.flesh_numbers, flesh[i].numbers, sizeof(flesh[i].numbers));
            for (const size_t offset : layout.flesh_speeds) put(flesh[i].row, offset, scaled(at<Vector>(flesh[i].row, offset), 1 / q));
        }
        for (size_t i = 0; i < swinging_count; ++i) {
            const auto& item = swinging[i]; put(item.end, layout.numbers, item.numbers); item.row[layout.wind] = item.wind;
            put(item.row, layout.speed, scaled(at<Vector>(item.row, layout.speed), 1 / q));
        }
        if (swinging != nearby) ::free(swinging);
    }
};

/** Runs the original solver, ``run``, for ``q`` sixtieths of a second. ``blow(place, wind)`` tells how the wind pushes there, seen from the
 *  actor, or returns false if the solver should add its own. */
template<class Run, class Blow> void evaluate(void* typed_job, float q, Blow&& blow, Run&& run) {
    auto* job = static_cast<uint8_t*>(typed_job);
    if (!job || !(q > 0) || !(q < 1)) { run(); return; }
    Changes changed(job, q); int32_t length = 0; auto* data = rows(job, layout.swinging, length);
    if (!changed.room(length)) { run(); return; }
    Numbers last{}; Step step; bool known = false;
    for (int32_t i = 0; i < length; ++i) {
        auto* row = data + static_cast<size_t>(i) * layout.row; const auto below = at<int32_t>(row, layout.below);
        // A row that settles after a reset first forgets its speed and then takes whole steps, all in this evaluation.
        if (!row[0] || below < 0 || below >= length || at<int32_t>(row, layout.warm) > 0) continue;
        auto* end = data + static_cast<size_t>(below) * layout.row; if (at<int32_t>(end, layout.above) != i) continue;
        const auto own = at<Numbers>(end, layout.numbers);
        if (!known || own.damping != last.damping || own.spring != last.spring) { step = shorter(own.damping, own.spring, q); last = own; known = true; }
        changed.swinging[changed.swinging_count++] = {row, end, own, row[layout.wind]};
        Numbers now{step.damping, own.stiffness * step.share, step.spring, own.mass * step.share}; auto speed = scaled(at<Vector>(row, layout.speed), q);
        // The solver has no number for the wind's strength on one row, so the wind comes in with the speed.
        Vector wind; if (row[layout.wind] && blow(at<Vector>(row, at<int32_t>(row, layout.above) < 0 ? layout.home : layout.place), wind)) {
            speed = scaled(speed, step.spring); speed.x += wind.x * step.share; speed.y += wind.y * step.share; speed.z += wind.z * step.share; now.spring = 1; row[layout.wind] = 0;
        }
        put(end, layout.numbers, now); put(row, layout.speed, speed);
    }
    data = rows(job, layout.flesh, length);
    for (int32_t i = 0; i < length && changed.flesh_count < Changes::bodies; ++i) {
        auto* row = data + static_cast<size_t>(i) * layout.flesh_row; if (at<int32_t>(row, layout.flesh_warm) > 0) continue;
        auto& body = changed.flesh[changed.flesh_count]; body.row = row; ::memcpy(body.numbers, row + layout.flesh_numbers, sizeof(body.numbers)); step = shorter(body.numbers[0], body.numbers[2], q);
        const float now[3] = {step.damping, body.numbers[1] * step.share, step.spring}; ::memcpy(row + layout.flesh_numbers, now, sizeof(now));
        for (const size_t offset : layout.flesh_speeds) put(row, offset, scaled(at<Vector>(row, offset), q));
        // An arm that comes close pushes by these two curves.
        if (!changed.flesh_count++) for (int k = 0; k < 2; ++k) {
            const size_t offset = k ? layout.side_keys : layout.up_keys; auto* from = at<uint8_t*>(job, offset); const auto size = at<int32_t>(job, offset + 8); auto* to = changed.copies[k];
            if (!from || size <= 0 || static_cast<size_t>(size) > Changes::keys) continue;
            ::memcpy(to, from, sizeof(Key) * static_cast<size_t>(size)); for (int32_t n = 0; n < size; ++n) { to[n].value *= step.share; to[n].in *= step.share; to[n].out *= step.share; }
            changed.curves[k] = from; put(job, offset, to);
        }
    }
    run();
}

struct Pin { const char* name; uintptr_t rva; unsigned char bytes[16]; };
#ifdef IDOLY_DARWIN_BRIDGE
inline constexpr Pin wind_numbers{"ActorSwing.ActorSwingManagerProperty.Get", 0x1960ffcu,
    {0xff, 0x83, 0x03, 0xd1, 0xef, 0x3b, 0x07, 0x6d, 0xed, 0x33, 0x08, 0x6d, 0xeb, 0x2b, 0x09, 0x6d}};
inline constexpr Pin wind_power{"ActorSwing.ActorSwingWindUtility.CalcWindPower", 0x1963afcu,
    {0xff, 0x43, 0x03, 0xd1, 0xef, 0x3b, 0x06, 0x6d, 0xed, 0x33, 0x07, 0x6d, 0xeb, 0x2b, 0x08, 0x6d}};
inline constexpr Pin root_known{"UnityEngine.Animations.Rigging.ReadOnlyTransformHandle.IsValid", 0x7609cd0u,
    {0xff, 0x43, 0x01, 0xd1, 0xfd, 0x7b, 0x04, 0xa9, 0xfd, 0x03, 0x01, 0x91, 0x08, 0x50, 0x40, 0x39}};
inline constexpr Pin root_pose{"UnityEngine.Animations.Rigging.ReadOnlyTransformHandle.GetGlobalTR", 0x7609b30u,
    {0xff, 0x43, 0x01, 0xd1, 0xfd, 0x7b, 0x04, 0xa9, 0xfd, 0x03, 0x01, 0x91, 0x08, 0x50, 0x40, 0x39}};
#else
inline constexpr Pin wind_numbers{"ActorSwing.ActorSwingManagerProperty.Get", 0x425b77cu,
    {0xef, 0x3b, 0xb9, 0x6d, 0xed, 0x33, 0x01, 0x6d, 0xeb, 0x2b, 0x02, 0x6d, 0xe9, 0x23, 0x03, 0x6d}};
inline constexpr Pin wind_power{"ActorSwing.ActorSwingWindUtility.CalcWindPower", 0x425dfccu,
    {0xff, 0x03, 0x02, 0xd1, 0xef, 0x3b, 0x02, 0x6d, 0xed, 0x33, 0x03, 0x6d, 0xeb, 0x2b, 0x04, 0x6d}};
inline constexpr Pin root_known{"UnityEngine.Animations.Rigging.ReadOnlyTransformHandle.IsValid", 0x8d9fa7cu,
    {0xff, 0x43, 0x02, 0xd1, 0xfe, 0x43, 0x00, 0xf9, 0x08, 0x50, 0x40, 0x39, 0x1f, 0x05, 0x00, 0x71}};
inline constexpr Pin root_pose{"UnityEngine.Animations.Rigging.ReadOnlyTransformHandle.GetGlobalTR", 0x8d9f9bcu,
    {0xff, 0x43, 0x02, 0xd1, 0xfe, 0x43, 0x00, 0xf9, 0x08, 0x50, 0x40, 0x39, 0x1f, 0x05, 0x00, 0x71}};
#endif
inline constexpr const Pin* pins[] = {&wind_numbers, &wind_power, &root_known, &root_pose};

struct Turn { float x = 0, y = 0, z = 0, w = 1; };
/** AnimationStream, ActorSwingManagerProperty, ActorSwingManagerPropertyData and ReadOnlyTransformHandle: the original takes each as a copy. */
struct Stream { uint8_t bytes[0x38]; };
struct WindHandles { uint8_t bytes[0xac]; };
struct WindNumbers { float weight, power_weight, root_weight, force[3], direction[3], rest[11]; int32_t warm; };
struct Handle { uint8_t bytes[0x18]; };
struct JobLayout { size_t root = 0x10, wind = 0xb8, wind_known = 0xa8, time = 0x164; };
inline constexpr JobLayout job_layout{};
static_assert(sizeof(WindNumbers) == 0x54, "The wind's numbers are returned in memory");

inline Vector turned_back(Turn q, Vector v) {
    const Vector t{2 * (q.z * v.y - q.y * v.z), 2 * (q.x * v.z - q.z * v.x), 2 * (q.y * v.x - q.x * v.y)};
    return {v.x + q.w * t.x + q.z * t.y - q.y * t.z, v.y + q.w * t.y + q.x * t.z - q.z * t.x, v.z + q.w * t.z + q.y * t.x - q.x * t.y};
}

/** The game's own wind, asked on the thread that evaluates the job, as the original solver does. */
class Wind {
public:
    using Numbers = WindNumbers (*)(const WindHandles*, const Stream*, const void*);
    using Power = Vector (*)(Vector, const WindNumbers*, float, const void*);
    using Known = bool (*)(const Handle*, const Stream*, const void*);
    using Pose = void (*)(const Handle*, const Stream*, Vector*, Turn*, const void*);
private:
    Numbers numbers_ = nullptr; Power power_ = nullptr; Known known_ = nullptr; Pose pose_ = nullptr;
public:
    void use(Numbers numbers, Power power, Known known, Pose pose) { numbers_ = numbers; power_ = power; known_ = known; pose_ = pose; }
    // Before the first frame. In a client with other code the solver keeps adding its wind itself.
    bool configure(uintptr_t image) {
        for (const Pin* pin : pins) if (::memcmp(reinterpret_cast<const void*>(image + pin->rva), pin->bytes, sizeof(pin->bytes))) return false;
        use(reinterpret_cast<Numbers>(image + wind_numbers.rva), reinterpret_cast<Power>(image + wind_power.rva),
            reinterpret_cast<Known>(image + root_known.rva), reinterpret_cast<Pose>(image + root_pose.rva));
        return true;
    }
    /** In one evaluation of one job. Most stages have no wind, and then it asks nothing more. */
    class Breeze {
        const Wind& wind_; const uint8_t* job_; const Stream* stream_; WindNumbers numbers_{}; Turn root_; bool asked_ = false, blows_ = false;
        bool ask() {
            asked_ = true; if (!wind_.numbers_ || !job_[job_layout.wind + job_layout.wind_known]) return false;
            auto stream = *stream_; const auto handles = at<WindHandles>(job_, job_layout.wind); numbers_ = wind_.numbers_(&handles, &stream, nullptr);
            bool strong = false; for (const float value : numbers_.force) strong |= value != 0;
            for (const float value : numbers_.rest) strong |= value != 0;
            if (!strong || (numbers_.direction[0] == 0 && numbers_.direction[1] == 0 && numbers_.direction[2] == 0)) return false;
            Handle root{}; ::memcpy(root.bytes, job_ + job_layout.root, 0x15); stream = *stream_;
            if (wind_.known_(&root, &stream, nullptr)) { Vector place; stream = *stream_; wind_.pose_(&root, &stream, &place, &root_, nullptr); }
            return true;
        }
    public:
        Breeze(const Wind& wind, const void* job, const void* stream) : wind_(wind), job_(static_cast<const uint8_t*>(job)), stream_(static_cast<const Stream*>(stream)) {}
        bool operator()(Vector place, Vector& out) {
            if (!asked_) blows_ = ask();
            if (!blows_) return false;
            out = turned_back(root_, wind_.power_(place, &numbers_, at<float>(job_, job_layout.time), nullptr)); return true;
        }
    };
};

/** How much of a sixtieth of a second an evaluation in the current frame stands for. Up to 60 frames per second it is all of it, as in the original. */
class Pace {
    // In 96 parts: they hold 120, 90, 80 and 72 frames per second exactly.
    static constexpr int32_t whole = 96, least = 12;
    std::atomic<int32_t> parts_{whole}; double last_ = 0, mean_ = 1 / 60.; bool quick_ = false;
public:
    float step() const { return static_cast<float>(parts_.load(std::memory_order_acquire)) / whole; }
    // At the start of every frame, on the game's thread. ``owned_hz``: the rate of the clock that an export gives the game, or 0.
    void frame(double now, uint32_t owned_hz) {
        int32_t parts = whole;
        if (owned_hz) { last_ = 0; mean_ = 1 / 60.; quick_ = false; if (owned_hz > 60) parts = static_cast<int32_t>(60 * whole / owned_hz); }
        else {
            const double took = last_ > 0 ? now - last_ : 0; last_ = now;
            if (!(took > 0) || took > .1) return; // The first frame, or the game stood still.
            mean_ += (took - mean_) * .1; const double part = mean_ * 60; quick_ = part < (quick_ ? .96 : .92);
            if (quick_) parts = static_cast<int32_t>(part * whole + .5);
        }
        parts_.store(parts < least ? least : parts, std::memory_order_release);
    }
};
}
