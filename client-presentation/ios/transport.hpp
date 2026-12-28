// Optional, account-free loopback transport. Unity calls stay on its own thread.
#include "settings_json.hpp"
#include "playback_json.hpp"
#include "media_json.hpp"
namespace {
// Preference replies stay within 8 KiB.
bool exchange_http(const char *method, const char *path, const char *body, char *output, size_t capacity) {
    char response[12289];
    return exchange_http(method,path,body,output,capacity,response,sizeof response,8192);
}
void *presentation_poll(void *) {
    MediaConfigMessage accepted_media; bool have_media = false;
    for (;;) {
        char settings[8193];
        if (exchange_http("GET","/client/presentation",nullptr,settings,sizeof settings)) {
            Config next;
            if (decode_settings(settings,&next) && accept_configuration(1,next)) {
                char report[1024], accepted[256]; status_json(report,sizeof report);
                exchange_http("POST","/client/presentation/status",report,accepted,sizeof accepted);
            }
        }
        // A missing/failed graphics endpoint must not suppress playback
        // preferences. Failed or rejected reads never publish a fallback value.
        if (exchange_http("GET","/client/playback",nullptr,settings,sizeof settings)) {
            PlaybackConfigMessage next;
            if (decode_playback_settings(settings,&next)
                    && accept_playback_configuration(1,next.revision,next.wait_for_orientation)) {
                char report[512], accepted[256]; playback_status_json(report,sizeof report);
                exchange_http("POST","/client/playback/status",report,accepted,sizeof accepted);
            }
        }
        if (exchange_http("GET","/client/media",nullptr,settings,sizeof settings)) {
            MediaConfigMessage next;
            if (decode_media_settings(settings,&next)
                    && (!have_media || next.revision > accepted_media.revision
                        || (next.revision == accepted_media.revision && next.same_values(accepted_media)))
                    && accept_media_configuration(1,next.revision,next.outfit_sort != 0)) {
                accepted_media = next; have_media = true;
            }
        }
        poll_phone_subtitles();
        poll_photo_pictures();
        poll_audience();
        poll_same_idol_pick();
        announce_guest_tiles();
        poll_mod_revision();
        pause_ms(2000);
    }
}
__attribute__((constructor)) void start_presentation() {
    if (started.exchange(true)) return;
    pthread_t installer, poller;
    // UnityFramework is already mapped when this dependency constructor runs.
    // Configure all original pointers and publish gates before Unity startup.
    if (mapped_unity_header()) install(nullptr);
    else {
        if (pthread_create(&installer,nullptr,install,nullptr)) { set_state("init_failed"); return; }
        pthread_detach(installer);
    }
    if (!pthread_create(&poller,nullptr,presentation_poll,nullptr)) pthread_detach(poller);
    else set_state("init_failed");
}
}
