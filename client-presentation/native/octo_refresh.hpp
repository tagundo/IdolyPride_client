// SPDX-License-Identifier: AGPL-3.0-or-later
// A changed outfit mod in the running game (docs/mods.md).
//
// The game asks for the list of its files once, while it starts. The original
// function for that works at any later time as well: it asks for the changes
// since the revision it holds, puts them over its rows and saves them. So the
// local server tells the revision of its list after a change, and the next
// frame of the game calls that function. An outfit that is loaded already stays
// until the game loads it again.
//
// Nothing is hooked. tools/audit_octo_refresh.py proves the three entries.
#pragma once
#ifndef IDOLY_DARWIN_BRIDGE
#include <atomic>
#include <cstddef>
#include <cstdint>
#include <cstring>
#endif

namespace idoly::presentation::octo_refresh {
struct Pin { const char *name; uintptr_t rva; unsigned char bytes[16]; };
#ifdef IDOLY_DARWIN_BRIDGE
inline constexpr Pin is_set_up{"Octo.OctoManager.get_IsSetupped", 0x6e798d8u,
    {0xf4, 0x4f, 0xbe, 0xa9, 0xfd, 0x7b, 0x01, 0xa9, 0xfd, 0x43, 0x00, 0x91, 0xd4, 0xd4, 0x01, 0xf0}};
inline constexpr Pin revision{"Octo.OctoManager.get_DbRevision", 0x6e79880u,
    {0xf4, 0x4f, 0xbe, 0xa9, 0xfd, 0x7b, 0x01, 0xa9, 0xfd, 0x43, 0x00, 0x91, 0xd3, 0xd4, 0x01, 0xf0}};
inline constexpr Pin update{"Octo.OctoManager.StartDbUpdate", 0x6e7cec4u,
    {0xf8, 0x5f, 0xbc, 0xa9, 0xf6, 0x57, 0x01, 0xa9, 0xf4, 0x4f, 0x02, 0xa9, 0xfd, 0x7b, 0x03, 0xa9}};
#else
inline constexpr Pin is_set_up{"Octo.OctoManager.get_IsSetupped", 0x8748574u,
    {0xfe, 0x0f, 0x1e, 0xf8, 0xf4, 0x4f, 0x01, 0xa9, 0x54, 0xc9, 0x00, 0x90, 0xd3, 0x8d, 0x00, 0xb0}};
inline constexpr Pin revision{"Octo.OctoManager.get_DbRevision", 0x8748520u,
    {0xfe, 0x0f, 0x1e, 0xf8, 0xf4, 0x4f, 0x01, 0xa9, 0x53, 0xc9, 0x00, 0x90, 0xd4, 0x8d, 0x00, 0xb0}};
inline constexpr Pin update{"Octo.OctoManager.StartDbUpdate", 0x874b238u,
    {0xfe, 0x0f, 0x1d, 0xf8, 0xf6, 0x57, 0x01, 0xa9, 0xf4, 0x4f, 0x02, 0xa9, 0x35, 0xc9, 0x00, 0xb0}};
#endif
inline constexpr const Pin *pins[] = {&is_set_up, &revision, &update};

inline constexpr char route[] = "/client/mods/revision";
inline constexpr double retry_seconds = 10;

// {"revision":12}. Anything else is no wish; 0 means that nothing has changed.
inline int32_t parse(const char *reply) {
    constexpr char head[] = "{\"revision\":";
    constexpr size_t start = sizeof head - 1;
    if (!reply || ::strncmp(reply, head, start)) return 0;
    int64_t value = 0;
    size_t at = start;
    for (; reply[at] >= '0' && reply[at] <= '9'; ++at) {
        value = value * 10 + (reply[at] - '0');
        if (value > 0x7fffffff) return 0;
    }
    return at > start && reply[at] == '}' && !reply[at + 1] ? static_cast<int32_t>(value) : 0;
}

class Refresh {
    bool (*is_set_up_)(const void *) = nullptr;
    int32_t (*revision_)(const void *) = nullptr;
    void (*update_)(void *, bool, const void *) = nullptr;
    std::atomic<int32_t> wanted_{0};
    double next_ = 0;
public:
    // Before the first frame. A client with other code keeps the update of the next start.
    bool configure(uintptr_t image) {
        for (const Pin *pin : pins)
            if (::memcmp(reinterpret_cast<const void *>(image + pin->rva), pin->bytes, sizeof pin->bytes)) return false;
        revision_ = reinterpret_cast<int32_t (*)(const void *)>(image + revision.rva);
        update_ = reinterpret_cast<void (*)(void *, bool, const void *)>(image + update.rva);
        is_set_up_ = reinterpret_cast<bool (*)(const void *)>(image + is_set_up.rva);
        return true;
    }
    // From the thread that asks the server.
    void want(int32_t revision) { wanted_.store(revision, std::memory_order_release); }
    // Every frame, on the game thread. The original answers later, also on that thread.
    void frame(double now, bool busy) {
        const int32_t wanted = wanted_.load(std::memory_order_acquire);
        if (wanted <= 0 || !is_set_up_ || busy || now < next_ || !is_set_up_(nullptr) || revision_(nullptr) == wanted) return;
        next_ = now + retry_seconds;
        update_(nullptr, false, nullptr);
    }
};
} // namespace idoly::presentation::octo_refresh
