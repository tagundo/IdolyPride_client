#pragma once
#ifndef IDOLY_DARWIN_BRIDGE
#include <cstddef>
#include <cstdint>
#include <cstring>
#endif
#include "presentation_math.hpp"

// Qua.UI.FitToChild sizes a text label and then lays out its first child.
// TextMeshPro draws every character of a fallback font in a hidden child mesh
// that it always makes the first child. So the layout moves the Hangul of such
// a label away from its Latin letters, digits and spaces. The mesh has the
// pivot and the coordinates of the text itself, so its place is the origin.
namespace idoly::presentation::label_layout {
using Method = const void;

struct Calls {
    bool (*alive)(void *, Method *) = nullptr;
    void *(*transform)(void *, Method *) = nullptr;
    int32_t (*child_count)(void *, Method *) = nullptr;
    void *(*child_at)(void *, int32_t, Method *) = nullptr;
    void *(*game_object)(void *, Method *) = nullptr;
    int32_t (*hide_flags)(void *, Method *) = nullptr;
    void *(*name)(void *, Method *) = nullptr;
    void (*set_position)(void *, const Vec3 *, Method *) = nullptr;
};

class Repair {
    static constexpr size_t child_ = 0x28;
    static constexpr int32_t hidden_ = 0x34; // HideFlags.DontSave
    static constexpr char mesh_[] = "TMP UI SubObject [";
    Calls api_{};

    template<class T> static T field(const void *object, size_t offset) {
        T value{}; ::memcpy(&value, static_cast<const char *>(object) + offset, sizeof value); return value;
    }
    bool text_mesh(void *child) const {
        void *object = api_.game_object(child, nullptr);
        // Ordinary children stop here, before a name is allocated.
        if (!object || (api_.hide_flags(object, nullptr) & hidden_) != hidden_) return false;
        void *name = api_.name(object, nullptr);
        constexpr int32_t length = sizeof mesh_ - 1;
        if (!name || field<int32_t>(name, 0x10) < length) return false;
        for (int32_t i = 0; i < length; ++i)
            if (field<uint16_t>(name, 0x14 + 2*static_cast<size_t>(i)) != static_cast<unsigned char>(mesh_[i])) return false;
        return true;
    }
public:
    void configure(const Calls &api) { api_ = api; }
    bool ready() const {
        return api_.alive && api_.transform && api_.child_count && api_.child_at && api_.game_object
            && api_.hide_flags && api_.name && api_.set_position;
    }
    // Only after the original layout, which itself creates the mesh and moves
    // it. Any failure leaves the label as the original laid it out.
    void after_layout(void *layout) const {
        try {
            if (!layout || !ready()) return;
            void *chosen = field<void *>(layout, child_);
            if (chosen && api_.alive(chosen, nullptr)) return; // The original moved this child instead.
            void *text = api_.transform(layout, nullptr);
            if (!text || api_.child_count(text, nullptr) < 1) return;
            void *first = api_.child_at(text, 0, nullptr);
            if (!first || !text_mesh(first)) return;
            const Vec3 origin{0, 0, 0};
            api_.set_position(first, &origin, nullptr);
        } catch (...) {}
    }
};
} // namespace idoly::presentation::label_layout
