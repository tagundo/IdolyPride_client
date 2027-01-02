// How much of the stage a live shows, on cameras that keep their numbers like Unity's.
#include "live_view.hpp"
#include <cassert>
#include <cstdio>
#include <string>
#include <vector>
using namespace idoly_live_view;

struct Camera { bool alive = true, physical = false; float fov = 60, focal = 20, sensor = 24; double size = 1; unsigned writes = 0; };
double tangent(double degrees) { return std::tan(degrees * 3.14159265358979323846 / 360); }
struct Ref {
    Camera* camera = nullptr;
    void* get(bool unity = false) const { return camera && (!unity || camera->alive) ? camera : nullptr; }
    void set(void* value) { camera = static_cast<Camera*>(value); }
    void clear() { camera = nullptr; }
};
struct Host {
    static Camera& at(void* camera) { return *static_cast<Camera*>(camera); }
    static float fov(void* camera) { return at(camera).fov; }
    static void set_fov(void* camera, float value) {
        auto& c = at(camera); ++c.writes; c.fov = value < .00001f ? .00001f : value > 179 ? 179 : value;
        if (c.physical) c.focal = static_cast<float>(c.sensor / 2 / tangent(c.fov));
    }
    static float focal(void* camera) { return at(camera).focal; }
    static void set_focal(void* camera, float value) {
        auto& c = at(camera); ++c.writes; c.focal = value;
        if (c.physical) c.fov = static_cast<float>(std::atan(c.sensor / 2 / value) * 360 / 3.14159265358979323846);
    }
    static bool physical(void* camera) { return at(camera).physical; }
    static void rescaled(void* camera, float ratio) { at(camera).size *= ratio; }
};
bool near(double a, double b, double by = 1e-4) { return std::fabs(a - b) <= by * (1 + std::fabs(b)); }

void the_picture_grows_by_the_choice_and_the_game_hears_its_own_angle() {
    for (const float by : {.1f, .5f, .8f, 1.2f, 2.f, 3.f}) {
        Lenses<Ref, Host> lenses; Camera camera;
        for (int frame = 0; frame < 240; ++frame) {
            const float asked = 20 + static_cast<float>(frame % 50);
            lenses.settle(by); lenses.set_fov(&camera, asked, true, by);
            assert(near(tangent(camera.fov), by * tangent(asked)) && lenses.fov(&camera) == asked && near(camera.size, by));
            // Code that reads the lens, works with it and writes it back never makes it drift.
            for (int again = 0; again < 5; ++again) lenses.set_fov(&camera, lenses.fov(&camera), false, by);
            assert(lenses.fov(&camera) == asked && near(tangent(camera.fov), by * tangent(asked)));
            assert(near(tangent(lenses.seen(&camera, asked)), by * tangent(asked)));
        }
        lenses.settle(1);
        assert(camera.fov == lenses.fov(&camera) && near(camera.fov, 20 + 239 % 50) && near(camera.size, 1, 1e-6));
    }
}

void a_physical_camera_keeps_its_film_gate() {
    Lenses<Ref, Host> lenses; Camera camera; camera.physical = true;
    for (int frame = 0; frame < 120; ++frame) {
        const float asked = 18 + static_cast<float>(frame % 60);
        lenses.set_focal(&camera, asked, true, 1.5f);
        camera.sensor = 20 + static_cast<float>(frame % 9); camera.fov = static_cast<float>(std::atan(camera.sensor / 2 / camera.focal) * 360 / 3.14159265358979323846);
        assert(near(camera.focal, asked / 1.5) && lenses.focal(&camera) == asked && near(tangent(lenses.fov(&camera)), camera.sensor / 2 / asked));
    }
    lenses.settle(.5f); // A new choice shows before the next picture.
    assert(near(camera.focal, (18 + 119 % 60) * 2) && near(lenses.focal(&camera), 18 + 119 % 60) && near(camera.size, .5));
    lenses.settle(1);
    assert(near(camera.focal, 18 + 119 % 60) && near(camera.size, 1, 1e-6));
    // The focal length of an ordinary camera says nothing about its picture.
    Camera plain_camera; lenses.set_fov(&plain_camera, 40, true, 2); lenses.set_focal(&plain_camera, 33, true, 2);
    assert(plain_camera.focal == 33 && lenses.focal(&plain_camera) == 33 && near(tangent(plain_camera.fov), 2 * tangent(40)));
}

void only_the_camera_work_of_a_live_is_touched() {
    Lenses<Ref, Host> lenses; Camera stage, lamp;
    lenses.set_fov(&lamp, 75, false, 2); // The depth camera of a light beam: written by somebody else.
    assert(lamp.fov == 75 && lenses.fov(&lamp) == 75 && lenses.seen(&lamp, 75) == 75);
    lenses.set_fov(&stage, 50, true, 1); // No live, or the camera work of the game.
    assert(stage.fov == 50 && stage.writes == 1 && lenses.fov(&stage) == 50 && stage.size == 1);
    lenses.set_fov(&stage, 50, true, 2); lenses.set_fov(&stage, 50, true, 1); // The live is over, the camera goes on.
    assert(stage.fov == 50 && lenses.fov(&stage) == 50 && near(stage.size, 1, 1e-6));
    for (const float odd : {0.f, -5.f, 179.f, 400.f}) { Camera other; lenses.set_fov(&other, odd, true, 2); assert(other.writes == 1 && lenses.fov(&other) >= 0); lenses.settle(1); }
    Camera cameras[7]; // More cameras than places: the others stay as the game made them.
    for (auto& camera : cameras) { lenses.set_fov(&camera, 50, true, 2); assert(lenses.fov(&camera) == 50); }
    assert(near(tangent(cameras[3].fov), 2 * tangent(50)) && cameras[4].fov == 50 && cameras[6].fov == 50);
    for (int i = 0; i < 4; ++i) cameras[i].alive = false;
    lenses.set_fov(&cameras[5], 50, true, 2); assert(near(tangent(cameras[5].fov), 2 * tangent(50))); // A destroyed camera gives its place back.
    const unsigned writes = cameras[0].writes; lenses.settle(1); assert(cameras[0].writes == writes && cameras[5].fov == 50);
}

void an_export_keeps_what_it_started_with() {
    Choice choice;
    assert(choice.frame(false, false, 150) == 1 && choice.frame(true, false, 150) == 1.5f && choice.frame(true, false, 80) == .8f);
    assert(choice.frame(true, true, 120) == 1.2f && choice.frame(true, true, 50) == 1.2f && choice.frame(true, false, 50) == .5f);
    // The next one of a queue: its scene is made while an export is at work already.
    assert(choice.frame(true, true, 90) == .9f && choice.frame(false, true, 90) == 1 && choice.frame(true, true, 130) == 1.3f && choice.frame(true, true, 40) == 1.3f);
}

void answers_and_callers() {
    for (const auto& row : std::vector<std::pair<std::string, int>>{{"}", 100}, {",\"view\":120}", 120}, {",\"view\":10}", 10}, {",\"view\":1000}", 1000},
            {"", 0}, {",\"view\":}", 0}, {",\"view\":9}", 0}, {",\"view\":1001}", 0}, {",\"view\":99999999999999999999}", 0}, {",\"view\":120", 0}, {",\"view\":120}x", 0},
            {",\"view\":-5}", 0}, {",\"view\":1.5}", 0}, {",\"other\":1}", 0}, {"} ", 0}}) assert(parse(row.first.c_str()) == row.second);
    std::vector<unsigned char> image(64); Pin pin{"here", 16, 8, {}}; for (int i = 0; i < 16; ++i) pin.bytes[i] = image[static_cast<size_t>(16 + i)] = static_cast<unsigned char>(i + 1);
    const auto base = reinterpret_cast<uintptr_t>(image.data());
    assert(present(pin, base) && !present(pin, base + 1) && !present(pin, 0));
    assert(!called_from(pin, base, base + 16) && called_from(pin, base, base + 20) && called_from(pin, base, base + 24) && !called_from(pin, base, base + 28) && !called_from(pin, 0, 20));
}

int main() {
    the_picture_grows_by_the_choice_and_the_game_hears_its_own_angle(); a_physical_camera_keeps_its_film_gate();
    only_the_camera_work_of_a_live_is_touched(); an_export_keeps_what_it_started_with(); answers_and_callers();
    std::puts("PASS");
}
