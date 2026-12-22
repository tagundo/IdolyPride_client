#pragma once
#ifndef IDOLY_DARWIN_BRIDGE
#include <cstddef>
#include <cstdint>
#include <cstdio>
#include <cstring>
#endif
#include "local_resource_policy.hpp"

// The game keeps the pictures of the player's photos in the official Firebase
// storage: two uploads for each shot, <id> and <id>_t, and later one lookup of
// a download address by name. Both now mean the local server. Nothing here
// calls an original function, because that storage is closed.
namespace idoly::presentation::photo_pictures {

// UniTask<T> of the original client. Without a source the result is already
// there, and the original awaiter continues at once.
struct Flag { void *source = nullptr; bool value = false; uint16_t token = 0; };
struct Text { void *source = nullptr, *value = nullptr; uint16_t token = 0; };
static_assert(sizeof(Flag) == 16 && __builtin_offsetof(Flag, value) == 8 && __builtin_offsetof(Flag, token) == 10, "UniTask<bool>");
static_assert(sizeof(Text) == 24 && __builtin_offsetof(Text, value) == 8 && __builtin_offsetof(Text, token) == 16, "UniTask<string>");

inline constexpr char route[] = "/client/photo-images/";
inline constexpr size_t max_original = 8*1024*1024, max_thumbnail = 1024*1024;

struct Calls {
    void *(*string)(const char *) = nullptr;
    // True only after the server has answered 200.
    bool (*post)(const char *, const void *, size_t) = nullptr;
};

// Game thread only.
class Pictures {
    Calls api_{};

    template<class T> static T field(const void *object, size_t offset) {
        T value{}; ::memcpy(&value, static_cast<const char *>(object) + offset, sizeof value); return value;
    }
    // Writes prefix and name, or returns false for a name that is not a picture's.
    template<size_t size> static bool path(void *name, const char *prefix, char (&output)[size]) {
        if (!name) return false;
        const auto length = field<int32_t>(name, 0x10);
        const auto *units = reinterpret_cast<const uint16_t *>(static_cast<const char *>(name) + 0x14);
        const size_t start = ::strlen(prefix);
        if (length <= 0 || start + static_cast<size_t>(length) >= size
                || !local_resources::picture_name(units, static_cast<size_t>(length))) return false;
        ::memcpy(output, prefix, start);
        for (int32_t i = 0; i < length; ++i) output[start + static_cast<size_t>(i)] = static_cast<char>(units[i]);
        output[start + static_cast<size_t>(length)] = 0;
        return true;
    }
public:
    void configure(const Calls &api) { api_ = api; }
    bool ready() const { return api_.string && api_.post; }
    // The caller holds the byte array, and the collector does not move objects.
    Flag upload(void *name, void *bytes) const {
        Flag result;
        char target[sizeof route + local_resources::max_picture_name];
        if (!api_.post || !bytes || !path(name, route, target)) return result;
        const auto size = field<uint64_t>(bytes, 0x18);
        const size_t end = ::strlen(target);
        const bool thumbnail = target[end-2] == '_' && target[end-1] == 't';
        if (!size || size > (thumbnail ? max_thumbnail : max_original)) return result;
        result.value = api_.post(target, static_cast<const char *>(bytes) + 0x20, static_cast<size_t>(size));
        return result;
    }
    // An empty address means that there is no picture; the client expects that.
    Text address(void *name) const {
        char url[sizeof local_resources::picture_prefix + local_resources::max_picture_name];
        Text result;
        if (api_.string) result.value = api_.string(path(name, local_resources::picture_prefix, url) ? url : "");
        return result;
    }
};
} // namespace idoly::presentation::photo_pictures
