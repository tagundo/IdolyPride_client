// Shorter steps of the sway solver, on a small solver that follows the described formula.
#include "actor_swing_step.hpp"
#include <cassert>
#include <cmath>
#include <cstdio>
#include <vector>
using namespace idoly_actor_swing;

struct List { uint8_t* data; int32_t length, capacity; };
struct Model {
    std::vector<uint8_t> job, rows_, flesh_; std::vector<Key> keys; List swinging{}, flesh{};
    explicit Model(int count, int bodies = 0, int key_count = 4) : job(0x168), rows_(static_cast<size_t>(count) * layout.row), flesh_(static_cast<size_t>(bodies) * layout.flesh_row), keys(static_cast<size_t>(key_count) * 2) {
        swinging = {rows_.data(), count, count}; flesh = {flesh_.data(), bodies, bodies};
        put(job.data(), layout.swinging, &swinging); put(job.data(), layout.flesh, &flesh);
        for (int i = 0; i < count; ++i) {
            auto* r = row(i); r[0] = 1; put(r, layout.above, int32_t{i - 1}); put(r, layout.below, int32_t{i + 1 < count ? i + 1 : -1});
            put(r, layout.numbers, Numbers{.4f, .01f, .5f, .3f}); put(r, layout.home, Vector{0, static_cast<float>(i), 0}); if (!i) put(r, layout.place, Vector{0, 9, 0});
        }
        for (int i = 0; i < bodies; ++i) { const float numbers[3] = {.3f, .01f, 1.f}; ::memcpy(body(i) + layout.flesh_numbers, numbers, sizeof(numbers)); }
        for (size_t i = 0; i < keys.size(); ++i) keys[i] = {static_cast<float>(i), 1, 2, 3, 4, 5};
        put(job.data(), layout.up_keys, keys.data()); put(job.data(), layout.up_keys + 8, int32_t{key_count}); put(job.data(), layout.side_keys, keys.data() + key_count); put(job.data(), layout.side_keys + 8, int32_t{key_count});
    }
    uint8_t* row(int i) { return rows_.data() + static_cast<size_t>(i) * layout.row; }
    uint8_t* body(int i) { return flesh_.data() + static_cast<size_t>(i) * layout.flesh_row; }
    Vector wind{}; float want = .1f;
    // One evaluation of the original: every end goes towards ``want`` along x, with its weight along y.
    void solve() {
        for (int i = 0; i < swinging.length; ++i) {
            auto* r = row(i); const auto below = at<int32_t>(r, layout.below); if (!r[0] || below < 0) continue;
            auto* end = row(below); const auto n = at<Numbers>(end, layout.numbers); auto v = at<Vector>(r, layout.speed), p = at<Vector>(end, layout.place);
            const float pull = (1 - n.damping) * (1 - n.damping), P = static_cast<float>(whole_pull); const Vector w = r[layout.wind] ? wind : Vector{};
            v = {P * (n.spring * v.x + pull * (want - p.x) + n.stiffness + w.x), P * (n.spring * v.y - pull * p.y - n.mass * .01f + w.y), P * (n.spring * v.z - pull * p.z + w.z)};
            put(r, layout.speed, v); put(end, layout.place, Vector{p.x + v.x, p.y + v.y, p.z + v.z});
        }
    }
};
const auto none = [](Vector, Vector&) { return false; };
bool near(double a, double b, double by = 1e-5) { return std::fabs(a - b) <= by; }

void steps_keep_the_movement() {
    for (double damping : {0., .02, .2, .5, .8, .99, 1.}) for (double spring : {0., .1, .5, 1., 1.4, 1.5}) for (int parts : {2, 3, 4}) {
        const double P = whole_pull, K = P * (1 - damping) * (1 - damping), r = P * spring; const auto s = shorter(damping, spring, 1. / parts);
        const double k = P * (1 - double(s.damping)) * (1 - double(s.damping)), c = P * double(s.spring);
        double m[2][2] = {{1, 0}, {0, 1}}; // (place, speed) after ``parts`` short steps
        for (int i = 0; i < parts; ++i) { const double a[2][2] = {{1 - k, c}, {-k, c}}, old[2][2] = {{m[0][0], m[0][1]}, {m[1][0], m[1][1]}}; for (int x = 0; x < 2; ++x) for (int y = 0; y < 2; ++y) m[x][y] = a[x][0] * old[0][y] + a[x][1] * old[1][y]; }
        assert(near(m[0][0] + m[1][1], 1 - K + r, 2e-5)); assert(near(m[0][0] * m[1][1] - m[0][1] * m[1][0], r, 2e-5));
        if (K > 1e-3) assert(near(s.share, k / K, 2e-3)); // A steady force holds it as far from home as before.
        assert(s.share > 0 && s.share <= 1);
    }
    for (double spring : {0., .5, 1.}) assert(near(shorter(1, spring, .5).share, shorter(.99, spring, .5).share, 3e-3)); // Without a pull home the share goes on evenly.
}

void half_steps_arrive_together() {
    Model whole(4), half(4), twice(4); whole.wind = half.wind = {.004f, .001f, -.002f}; whole.row(1)[layout.wind] = half.row(1)[layout.wind] = 1; double worst = 0, before = 0;
    int asked = 0; const auto blow = [&](Vector place, Vector& out) { const auto here = at<Vector>(half.row(1), layout.place); assert(place.x == here.x && place.y == here.y); ++asked; out = half.wind; return true; };
    for (int i = 0; i < 90; ++i) {
        whole.solve(); twice.solve(); twice.solve(); for (int k = 0; k < 2; ++k) evaluate(half.job.data(), .5f, blow, [&] { half.solve(); });
        for (int k = 1; k < 4; ++k) { const auto a = at<Vector>(whole.row(k), layout.place), b = at<Vector>(half.row(k), layout.place), c = at<Vector>(twice.row(k), layout.place);
            worst = std::fmax(worst, std::hypot(a.x - b.x, a.y - b.y, a.z - b.z)); if (k != 2) before = std::fmax(before, std::hypot(a.x - c.x, a.y - c.y, a.z - c.z)); }
    }
    assert(asked == 180); const auto a = at<Vector>(whole.row(2), layout.place), b = at<Vector>(half.row(2), layout.place);
    assert(near(a.x, b.x, 1e-6) && near(a.y, b.y, 1e-6) && near(a.z, b.z, 1e-6)); // Where the wind and the weight hold it.
    assert(worst < .014 && before > .03);
}

void everything_is_given_back() {
    for (int count : {5, 400}) for (int key_count : {4, 40}) { // More rows than fit the stack, more keys than it copies.
        Model m(count, 2, key_count); m.row(1)[layout.wind] = 1; put(m.row(2), layout.warm, int32_t{3}); m.row(3)[0] = 0; for (int i = 0; i < count; ++i) put(m.row(i), layout.speed, Vector{.25f, .5f, 1});
        for (const size_t offset : layout.flesh_speeds) put(m.body(0), offset, Vector{.25f, .5f, 1});
        const auto job = m.job, rows_before = m.rows_, flesh_before = m.flesh_; const auto step = shorter(.4f, .5f, .5); int runs = 0;
        evaluate(m.job.data(), .5f, [](Vector, Vector& out) { out = {.01f, 0, 0}; return true; }, [&] {
            ++runs; const auto plain = at<Numbers>(m.row(1), layout.numbers), windy = at<Numbers>(m.row(2), layout.numbers), settling = at<Numbers>(m.row(3), layout.numbers), off = at<Numbers>(m.row(4), layout.numbers);
            assert(plain.spring == step.spring && plain.damping == step.damping && plain.stiffness == .01f * step.share && plain.mass == .3f * step.share && at<Vector>(m.row(0), layout.speed).z == .5f);
            assert(windy.spring == 1 && !m.row(1)[layout.wind] && near(at<Vector>(m.row(1), layout.speed).x, .125 * step.spring + .01 * step.share, 1e-7) && near(at<Vector>(m.row(1), layout.speed).z, .5 * step.spring, 1e-7));
            for (const auto& same : {settling, off}) assert(same.damping == .4f && same.stiffness == .01f && same.spring == .5f && same.mass == .3f);
            assert(at<Vector>(m.row(2), layout.speed).z == 1 && at<Vector>(m.row(3), layout.speed).z == 1);
            const auto flesh = shorter(.3f, 1, .5); assert(at<float>(m.body(1), layout.flesh_numbers) == flesh.damping && at<float>(m.body(1), layout.flesh_numbers + 8) == flesh.spring); for (const size_t offset : layout.flesh_speeds) assert(at<Vector>(m.body(0), offset).y == .25f);
            const auto* up = at<const Key*>(m.job.data(), layout.up_keys); const auto* side = at<const Key*>(m.job.data(), layout.side_keys); assert((up == m.keys.data()) == (key_count > 32) && (side == m.keys.data() + key_count) == (key_count > 32));
            if (key_count <= 32) assert(up[3].time == 3 && up[3].value == flesh.share && up[3].in == 2 * flesh.share && up[3].out == 3 * flesh.share && up[3].in_weight == 4 && side[0].time == 4 && side[0].value == flesh.share);
            put(m.job.data(), job_layout.time, 7.f); // The solver's own clock stays what it made of it.
        });
        assert(runs == 1 && at<float>(m.job.data(), job_layout.time) == 7); auto after = m.job; put(after.data(), job_layout.time, 0.f);
        assert(after == job && m.flesh_ == flesh_before); m.row(1)[0] = 1; assert(near(at<Vector>(m.row(1), layout.speed).x, (.125 * step.spring + .01 * step.share) * 2, 1e-6)); put(m.row(1), layout.speed, Vector{.25f, .5f, 1}); assert(m.rows_ == rows_before);
    }
}

void an_error_in_the_solver_leaves_the_rows_in_order() {
    Model m(3, 1); const auto job = m.job, rows_before = m.rows_, flesh_before = m.flesh_; bool thrown = false;
    try { evaluate(m.job.data(), .5f, none, [&] { assert(m.rows_ != rows_before); throw 1; }); } catch (int) { thrown = true; }
    assert(thrown && m.job == job && m.rows_ == rows_before && m.flesh_ == flesh_before);
}

void a_whole_step_and_strange_lists_stay_alone() {
    Model m(3, 1); const auto job = m.job, rows_before = m.rows_; int runs = 0; const auto never = [](Vector, Vector&) -> bool { assert(false); return true; }; m.row(0)[layout.wind] = 1;
    const auto changed = m.rows_; for (const float q : {1.f, 0.f, -1.f, 2.f, NAN}) evaluate(m.job.data(), q, never, [&] { ++runs; assert(m.job == job && m.rows_ == changed); });
    evaluate(nullptr, .5f, never, [&] { ++runs; }); assert(runs == 6);
    for (const List broken : {List{nullptr, 3, 3}, List{m.rows_.data(), 4, 3}, List{m.rows_.data(), -1, 3}, List{m.rows_.data(), 9000, 9000}}) { m.swinging = broken; m.flesh = broken; evaluate(m.job.data(), .5f, never, [&] { ++runs; }); }
    put(m.job.data(), layout.swinging, uintptr_t{0}); put(m.job.data(), layout.flesh, uintptr_t{0}); evaluate(m.job.data(), .5f, never, [&] { ++runs; }); assert(runs == 11 && m.rows_ == changed);
    Model told(3); told.row(0)[layout.wind] = 1; evaluate(told.job.data(), .5f, none, [&] { assert(told.row(0)[layout.wind] == 1 && at<Numbers>(told.row(1), layout.numbers).spring < 1); });
    Model first(3); first.row(0)[layout.wind] = 1; evaluate(first.job.data(), .5f, [](Vector place, Vector&) { assert(place.y == 0); return false; }, [] {}); // The first of a strand is where its parent holds it.
    Model stranger(3); put(stranger.row(0), layout.below, int32_t{2}); put(stranger.row(0), layout.speed, Vector{1, 1, 1}); const auto once = shorter(.4f, .5f, .5);
    evaluate(stranger.job.data(), .5f, none, [&] { assert(at<Numbers>(stranger.row(2), layout.numbers).spring == once.spring && at<Vector>(stranger.row(0), layout.speed).x == 1); }); // Its end belongs to row 1.
}

WindNumbers now{}; int asked_numbers = 0, asked_power = 0, asked_pose = 0; bool has_root = true;
WindNumbers numbers_of(const WindHandles* handles, const Stream* stream, const void* method) { ++asked_numbers; assert(handles->bytes[job_layout.wind_known] == 1 && stream->bytes[0] == 9 && !method); return now; }
Vector power_of(Vector place, const WindNumbers* numbers, float time, const void* method) { ++asked_power; assert(numbers->direction[0] == now.direction[0] && time == 2.5f && !method); return {place.x, 2, 3}; }
bool root_is(const Handle* root, const Stream* stream, const void*) { assert(root->bytes[0] == 5 && stream->bytes[0] == 9); return has_root; }
void pose_of(const Handle*, const Stream*, Vector* place, Turn* turn, const void*) { ++asked_pose; *place = {1, 2, 3}; *turn = {0, std::sin(.5f), 0, std::cos(.5f)}; } // One radian around y.

void the_wind_is_asked_once_and_seen_from_the_actor() {
    uint8_t job[0x168]{}; Stream stream{}; stream.bytes[0] = 9; job[job_layout.root] = 5; put(job, job_layout.time, 2.5f); Wind wind; Vector out;
    { Wind::Breeze breeze(wind, job, &stream); assert(!breeze({}, out)); } // Unknown code.
    wind.use(numbers_of, power_of, root_is, pose_of); { Wind::Breeze breeze(wind, job, &stream); assert(!breeze({}, out) && !asked_numbers); } // No manager.
    job[job_layout.wind + job_layout.wind_known] = 1; now.weight = now.power_weight = now.root_weight = 1; now.direction[0] = 1;
    { Wind::Breeze breeze(wind, job, &stream); assert(!breeze({}, out) && !breeze({}, out) && asked_numbers == 1 && !asked_pose && !asked_power); } // Calm.
    now.rest[0] = .5f; now.direction[0] = 0; { Wind::Breeze breeze(wind, job, &stream); assert(!breeze({}, out)); } now.direction[0] = 1; asked_numbers = 0;
    { Wind::Breeze breeze(wind, job, &stream); assert(breeze({1, 0, 0}, out) && near(out.x, std::cos(1.) - 3 * std::sin(1.)) && near(out.y, 2) && near(out.z, std::sin(1.) + 3 * std::cos(1.))); assert(breeze({5, 0, 0}, out) && asked_numbers == 1 && asked_pose == 1 && asked_power == 2); }
    has_root = false; { Wind::Breeze breeze(wind, job, &stream); assert(breeze({1, 0, 0}, out) && near(out.x, 1) && near(out.z, 3) && asked_pose == 1); }
}

void the_pace_follows_the_frames() {
    double now_ = 100; Pace pace; assert(pace.step() == 1); const auto play = [&](double hz, int frames) { for (int i = 0; i < frames; ++i) { now_ += 1 / hz; pace.frame(now_, 0); } return pace.step(); };
    for (const double hz : {60., 30., 24., 61.5, 15.}) assert(play(hz, 300) == 1); // As the original.
    assert(play(120, 120) == .5f); assert(play(90, 120) == 64 / 96.f); assert(play(240, 120) == .25f); assert(play(2000, 400) == 12 / 96.f); assert(play(60, 200) == 1);
    play(120, 100); now_ += 5; pace.frame(now_, 0); assert(pace.step() == .5f); // A loading screen says nothing about the pace.
    now_ += 1 / 60.; pace.frame(now_, 0); assert(pace.step() > .5f && pace.step() < .6f); assert(play(120, 120) == .5f);
    play(60, 200); for (int i = 0; i < 600; ++i) { now_ += 1 / (i % 2 ? 57. : 63.); pace.frame(now_, 0); assert(pace.step() == 1); } // A display of 60 Hz with uneven frames.
    double sum = 0, took = 0; for (int i = 0; i < 3000; ++i) { const double frame = 1 / (80. + 60 * ((i * 7919) % 100) / 100.); now_ += frame; took += frame; pace.frame(now_, 0); sum += pace.step() / 60; } assert(near(sum / took, 1, .01)); // Uneven frames add up to the time that passed.
    for (int i = 0; i < 5; ++i) { now_ += .9; pace.frame(now_, 120); assert(pace.step() == .5f); } for (const uint32_t hz : {60u, 30u}) { pace.frame(now_ += .01, hz); assert(pace.step() == 1); } // An export's frames take as long as they take.
    pace.frame(now_ += 1 / 120., 0); assert(pace.step() == 1); assert(play(120, 120) == .5f);
}

int main() {
    steps_keep_the_movement(); half_steps_arrive_together(); everything_is_given_back(); an_error_in_the_solver_leaves_the_rows_in_order(); a_whole_step_and_strange_lists_stay_alone(); the_wind_is_asked_once_and_seen_from_the_actor(); the_pace_follows_the_frames();
    std::puts("PASS");
}
