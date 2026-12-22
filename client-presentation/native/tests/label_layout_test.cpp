// The shipping label hook on a small model of Unity. The original layout and
// the mesh that TextMeshPro creates follow the disassembly of 6.1.1.
#include <atomic>
#include <cassert>
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <deque>
#include <stdexcept>
#include <string>
#include <vector>

#include "../label_layout.hpp"

using namespace idoly::presentation;
using Method = const void;

struct Node {
    std::string name;
    int32_t flags = 0;
    bool alive = true;
    Node *parent = nullptr;
    std::vector<Node *> children;
    Vec2 low{}, high{}, pivot{.5f, .5f}, delta{}, place{}; // anchors, sizeDelta, anchoredPosition
};
struct Text { void *klass = nullptr, *monitor = nullptr; int32_t length = 0; uint16_t units[64]{}; };
static_assert(offsetof(Text, length) == 0x10 && offsetof(Text, units) == 0x14);
// One Qua.UI.FitToChild. `label` is outside the fields that the hook knows.
struct Fit {
    char head[0x28]{}; Node *child = nullptr; void *padding = nullptr;
    int32_t alignment = 4; bool control_self = true; Node *label = nullptr;
    bool hangul = true; int pages = 1; Vec2 wanted{200, 40};
};
static_assert(offsetof(Fit, child) == 0x28 && offsetof(Fit, alignment) == 0x38 && offsetof(Fit, control_self) == 0x3c);

static std::deque<Node> nodes;
static std::deque<Text> texts;
static Node *node(const char *name, Node *parent = nullptr) {
    nodes.push_back({}); Node *made = &nodes.back(); made->name = name; made->parent = parent;
    if (parent) parent->children.push_back(made);
    return made;
}
static float size(const Node *n, int axis) {
    const float own = axis ? n->delta.y : n->delta.x;
    if (!n->parent) return own;
    return own + (axis ? n->high.y - n->low.y : n->high.x - n->low.x) * size(n->parent, axis);
}
static float anchor(const Node *n, int axis) { // In the parent's own coordinates.
    const float low = axis ? n->low.y : n->low.x, high = axis ? n->high.y : n->high.x;
    const float pivot = axis ? n->pivot.y : n->pivot.x, parent = axis ? n->parent->pivot.y : n->parent->pivot.x;
    return (low + (high - low) * pivot - parent) * size(n->parent, axis);
}
static Vec3 local(const Node *n) { return {anchor(n, 0) + n->place.x, anchor(n, 1) + n->place.y, 0}; }

// Unity and TextMeshPro calls that the hook uses.
static int calls, fail_at; // Throw at this call, counted from one.
static void step() { if (++calls == fail_at) throw std::runtime_error("managed"); }
static bool object_alive(void *object, Method *) { step(); return object && static_cast<Node *>(object)->alive; }
static void *component_transform(void *self, Method *) { step(); return static_cast<Fit *>(self)->label; }
static int32_t child_count(void *n, Method *) { step(); return static_cast<int32_t>(static_cast<Node *>(n)->children.size()); }
static void *child_at(void *n, int32_t i, Method *) { step(); return static_cast<Node *>(n)->children.at(static_cast<size_t>(i)); }
static void *game_object(void *n, Method *) { step(); return n; }
static int32_t hide_flags(void *n, Method *) { step(); return static_cast<Node *>(n)->flags; }
static int names;
static void *object_name(void *n, Method *) {
    step(); ++names; texts.push_back({}); Text &text = texts.back();
    for (char c : static_cast<Node *>(n)->name) text.units[text.length++] = static_cast<unsigned char>(c);
    return &text;
}
static int writes;
static void set_position(void *object, const Vec3 *value, Method *) {
    step(); ++writes; Node *n = static_cast<Node *>(object);
    n->place = {value->x - anchor(n, 0), value->y - anchor(n, 1)};
}

// The original SetLayout with its two parts: size the label, then place a child.
static int originals; static Method *seen_method; static bool original_throws;
static void add_mesh(Fit &fit) {
    static int serial;
    Node *mesh = node(("TMP UI SubObject [page " + std::to_string(++serial) + "]").c_str());
    mesh->flags = 0x34; mesh->parent = fit.label; mesh->low = {0, 0}; mesh->high = {1, 1}; mesh->pivot = fit.label->pivot;
    fit.label->children.insert(fit.label->children.begin(), mesh); // SetAsFirstSibling
}
static void original_layout(void *self, int32_t axis, Method *method) {
    ++originals; seen_method = method;
    if (original_throws) throw std::runtime_error("original");
    Fit &fit = *static_cast<Fit *>(self);
    if (fit.control_self) {
        // The preferred size call parses the text and so creates the meshes.
        int present = 0; for (Node *n : fit.label->children) present += n->flags == 0x34;
        for (; fit.hangul && present < fit.pages; ++present) add_mesh(fit);
        (axis ? fit.label->delta.y : fit.label->delta.x) = axis ? fit.wanted.y : fit.wanted.x;
    }
    if (fit.label->children.empty()) return;
    Node *child = fit.child && fit.child->alive ? fit.child : fit.label->children[0];
    child->low = child->high = {0, 1};
    const bool mesh = child->flags == 0x34; // The mesh is no layout element: its size is 0.
    const float w = mesh ? 0 : 30, whole = size(fit.label, axis);
    if (axis) {
        child->delta.y = w;
        child->place.y = -w * (1 - child->pivot.y) - (fit.alignment / 3) * .5f * (whole - w);
    } else {
        child->delta.x = w;
        child->place.x = w * child->pivot.x + (fit.alignment % 3) * .5f * (whole - w);
    }
}

std::atomic<bool> ready{true};
static bool on_game_thread = true;
static bool game_call(bool establish) { assert(!establish); return on_game_thread; }
struct { bool active = true; bool activated() const { return active; } } korean_fallback;
#include "label_layout_hook.inc" // The section of bridge.cpp.

static Method *const garbage = reinterpret_cast<Method *>(0x7ee5);
static void lay_out(Fit &fit, bool repaired = true) {
    for (int axis : {0, 1}) {
        const int before = originals;
        if (repaired) label_layout_hook(&fit, axis, garbage); else original_layout(&fit, axis, garbage);
        assert(originals == before + 1 && seen_method == garbage);
    }
}
static bool near(float a, float b) { return std::fabs(a - b) < .001f; }
static bool at_origin(const Node *n) { const Vec3 at = local(n); return near(at.x, 0) && near(at.y, 0); }
static Fit label(int alignment, Vec2 pivot) {
    Fit fit; fit.label = node("Label", node("Canvas")); fit.label->pivot = pivot; fit.alignment = alignment; return fit;
}

int main() {
    label_layout::Calls api{object_alive, component_transform, child_count, child_at, game_object, hide_flags, object_name, set_position};
    label_layout_original = original_layout;
    Fit unconfigured = label(4, {0, .5f}); lay_out(unconfigured); // Not ready: only the original runs.
    assert(!label_repair.ready() && !at_origin(unconfigured.label->children[0]) && !calls);
    label_repair.configure(api); assert(label_repair.ready());

    int moved = 0;
    for (int alignment = 0; alignment < 9; ++alignment) for (float x : {0.f, .5f, 1.f}) for (float y : {0.f, .5f, 1.f}) {
        // The defect: the shift that follows from the original code.
        Fit broken = label(alignment, {x, y}); lay_out(broken, false);
        const Vec3 at = local(broken.label->children[0]);
        const float dx = ((alignment % 3) * .5f - x) * 200, dy = (1 - y - (alignment / 3) * .5f) * 40;
        assert(near(at.x, dx) && near(at.y, dy)); moved += !near(dx, 0) || !near(dy, 0);
        // The hook puts the Hangul back, at the first layout and after every new text.
        Fit fixed = label(alignment, {x, y});
        for (Vec2 wanted : {Vec2{200, 40}, Vec2{320, 80}, Vec2{40, 30}}) {
            fixed.wanted = wanted; lay_out(fixed);
            assert(at_origin(fixed.label->children[0]) && near(size(fixed.label, 0), wanted.x));
        }
        // A second page of glyphs is a new first child; the older mesh stays right.
        fixed.pages = 2; lay_out(fixed);
        assert(fixed.label->children.size() == 2 && at_origin(fixed.label->children[0]) && at_origin(fixed.label->children[1]));
    }
    assert(moved == 72);

    // The original's own choice, ordinary children and Latin labels stay as they are.
    auto unchanged = [](Fit &fit, int allowed_names) {
        const int before = writes; names = 0; lay_out(fit); assert(writes == before && names == allowed_names);
    };
    Fit chosen = label(4, {0, .5f}); chosen.hangul = false; chosen.child = node("Chosen", chosen.label); unchanged(chosen, 0);
    chosen.hangul = true; unchanged(chosen, 0); assert(at_origin(chosen.label->children[0])); // The mesh was not touched.
    chosen.child->alive = false; lay_out(chosen); assert(at_origin(chosen.label->children[0])); // Destroyed counts as none.
    Fit ordinary = label(4, {0, .5f}); ordinary.hangul = false; node("TMP UI SubObject [visible]", ordinary.label); unchanged(ordinary, 0);
    Fit partly = label(4, {0, .5f}); partly.hangul = false; node("TMP UI SubObject [other]", partly.label)->flags = 0x14; unchanged(partly, 0);
    Fit hidden = label(4, {0, .5f}); hidden.hangul = false; node("Hidden", hidden.label)->flags = 0x34; unchanged(hidden, 2);
    node("TMP UI SubObject", hidden.label)->flags = 0x34; std::swap(hidden.label->children[0], hidden.label->children[1]); unchanged(hidden, 2);
    Fit latin = label(4, {0, .5f}); latin.hangul = false; unchanged(latin, 0);
    calls = 0; label_layout_hook(&latin, 0, garbage); assert(calls == 2); // GetChild(0) of a label without children throws.

    // Other languages, another thread and an unfinished start keep the original layout alone.
    for (int kind = 0; kind < 3; ++kind) {
        korean_fallback.active = kind != 0; on_game_thread = kind != 1; ready = kind != 2;
        Fit other = label(4, {0, .5f}); const int before = calls; lay_out(other);
        assert(calls == before && !at_origin(other.label->children[0]));
    }
    korean_fallback.active = on_game_thread = true; ready = true;

    // An exception of any added call ends the repair only; the original's own one passes.
    Fit counted = label(4, {0, .5f}); calls = 0; label_layout_hook(&counted, 0, garbage); const int total = calls;
    assert(total == 7);
    for (int i = 1; i <= total; ++i) {
        Fit fit = label(4, {0, .5f}); calls = 0; fail_at = i; const int before = originals;
        label_layout_hook(&fit, 0, garbage); fail_at = 0;
        assert(originals == before + 1 && fit.label->children[0]->low.y == 1);
    }
    Fit thrown = label(4, {0, .5f}); original_throws = true; calls = 0;
    try { label_layout_hook(&thrown, 0, garbage); assert(false); } catch (const std::runtime_error &error) { assert(!std::strcmp(error.what(), "original")); }
    original_throws = false; assert(!calls);
    label_repair.after_layout(nullptr); assert(!calls);
    Fit gone = label(4, {0, .5f}); gone.label = nullptr; label_repair.after_layout(&gone); assert(calls == 1);
    std::puts("PASS");
}
