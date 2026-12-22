// The shipping photo hooks against a local test server: PORT. Every input line
// is one command, every output line its answer.
#include <arpa/inet.h>
#include <atomic>
#include <csignal>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <ctime>
#include <errno.h>
#include <fcntl.h>
#include <fstream>
#include <iostream>
#include <netinet/in.h>
#include <poll.h>
#include <sstream>
#include <string>
#include <sys/socket.h>
#include <sys/time.h>
#include <type_traits>
#include <unistd.h>
#include <vector>

#include "../phone_subtitles.hpp"
#include "../photo_pictures.hpp"

using namespace idoly::presentation;
using Method = const void;
static uint16_t port;
static unsigned connections, signals;
static int test_connect(int fd, const sockaddr *address, socklen_t size) {
    sockaddr_in value; std::memcpy(&value, address, size);
    if (value.sin_family != AF_INET || value.sin_port != htons(8080) || value.sin_addr.s_addr != htonl(INADDR_LOOPBACK)) std::abort();
    value.sin_port = htons(port); ++connections;
    return ::connect(fd, reinterpret_cast<sockaddr *>(&value), sizeof value);
}
#define connect test_connect
namespace {
#include "../loopback_http.hpp"
namespace phone = idoly::presentation::phone_subtitles;
#include "photo_hooks.inc" // The section of bridge.cpp.
}

// IL2CPP objects as the game passes them.
static std::vector<uint64_t> managed_string(const std::string &text) {
    std::vector<uint64_t> object(4 + text.size());
    auto *bytes = reinterpret_cast<char *>(object.data());
    const auto length = static_cast<int32_t>(text.size()); std::memcpy(bytes + 0x10, &length, 4);
    for (size_t i = 0; i < text.size(); ++i) {
        const auto unit = static_cast<uint16_t>(text[i] == '?' ? 0xac00 : static_cast<unsigned char>(text[i]));
        std::memcpy(bytes + 0x14 + 2 * i, &unit, 2);
    }
    return object;
}
static std::vector<uint64_t> managed_bytes(const std::string &data) {
    std::vector<uint64_t> object(4 + (data.size() + 7) / 8);
    object[3] = data.size(); std::memcpy(object.data() + 4, data.data(), data.size());
    return object;
}
// Like a collector that stops the thread every few milliseconds.
static void interrupt(long microseconds) {
    struct sigaction action{}; action.sa_handler = [](int) { ++signals; }; sigaction(SIGALRM, &action, nullptr);
    const itimerval timer{{0, microseconds}, {0, microseconds}}; setitimer(ITIMER_REAL, &timer, nullptr);
}
static std::string last;
static void *string_new(const char *text) { last = text; return &last; }

int main(int count, char **values) {
    if (count != 2) return 2;
    static_assert(std::is_trivially_copyable_v<pictures::Flag> && std::is_trivially_copyable_v<pictures::Text>);
    port = static_cast<uint16_t>(std::atoi(values[1]));
    // The official storage: a call would end the test.
    photo_upload_original = [](int32_t, void *, void *, void *, Method *) -> pictures::Flag { std::abort(); };
    photo_download_url_original = [](int32_t, void *, void *, Method *) -> pictures::Text { std::abort(); };
    if (picture_store.ready()) return 3;
    auto early = managed_string("a"), one = managed_bytes("x");
    if (photo_upload_hook(0, early.data(), one.data(), nullptr, nullptr).value || photo_download_url_hook(0, early.data(), nullptr, nullptr).value
            || connections) return 4; // Unconfigured: fails closed.
    pictures::Calls calls; calls.string = string_new; calls.post = photo_post;
    picture_store.configure(calls);
    if (!picture_store.ready()) return 5;
    long interval = 0;
    for (std::string command, name; std::cin >> command;) {
        if (command == "upload") {
            std::string file; std::cin >> name >> file;
            std::ifstream stream(file, std::ios::binary);
            std::ostringstream read; if (stream) read << stream.rdbuf();
            const std::string data = read.str();
            auto text = managed_string(name), bytes = managed_bytes(data);
            connections = 0; const double begun = monotonic_seconds();
            interrupt(interval);
            const pictures::Flag result = photo_upload_hook(0, name == "-" ? nullptr : text.data(), file == "-" ? nullptr : bytes.data(), nullptr, nullptr);
            interrupt(0);
            if (result.source || result.token) return 6;
            std::printf("%d %u %.0f\n", result.value, connections, (monotonic_seconds() - begun) * 1000);
        } else if (command == "url") {
            std::cin >> name; auto text = managed_string(name);
            const pictures::Text result = photo_download_url_hook(1, name == "-" ? nullptr : text.data(), nullptr, nullptr);
            if (result.source || result.token || result.value != &last) return 7;
            std::printf("[%s]\n", last.c_str());
        } else if (command == "ticks") {
            unsigned ticks; std::cin >> ticks; connections = 0;
            while (ticks--) poll_photo_pictures();
            std::printf("%u\n", connections);
        } else if (command == "installed") {
            photo_hooks_installed = true; std::puts("ok");
        } else if (command == "lost") { // The subtitles, polled by the same thread, find no server.
            char output[16], response[64];
            std::printf("%d\n", exchange_http("GET", "/gone", nullptr, output, sizeof output, response, sizeof response, 15));
        } else if (command == "signals") { // During the uploads that follow.
            interval = 3000; std::puts("ok");
        } else if (command == "signalled") std::printf("%d\n", signals > 100);
        else return 8;
        std::fflush(stdout);
    }
}
