// The bridge's own transport against a local test server: PORT PATH LIMIT.
// With only PORT it runs the bridge's catalog poll: every input line is a number
// of ticks, answered with the requests they made and the revision in use.
#include <arpa/inet.h>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <ctime>
#include <errno.h>
#include <fcntl.h>
#include <iostream>
#include <netinet/in.h>
#include <poll.h>
#include <pthread.h>
#include <sys/socket.h>
#include <sys/time.h>
#include <unistd.h>
#include <vector>

#include "../phone_subtitles.hpp"

static uint16_t port;
static unsigned requests;
static int test_connect(int fd,const sockaddr *address,socklen_t size) {
    sockaddr_in value;std::memcpy(&value,address,size);
    if (value.sin_family!=AF_INET || value.sin_port!=htons(8080) || value.sin_addr.s_addr!=htonl(INADDR_LOOPBACK)) std::abort();
    value.sin_port=htons(port);++requests;
    return ::connect(fd,reinterpret_cast<sockaddr *>(&value),sizeof value);
}
#define connect test_connect
namespace {
#include "../loopback_http.hpp"
namespace phone=idoly::presentation::phone_subtitles;
pthread_mutex_t phone_mutex=PTHREAD_MUTEX_INITIALIZER;
phone::Catalog phone_catalog;
phone::Pace phone_pace;
#include "phone_poll.inc" // poll_phone_subtitles() as it is in bridge.cpp.
}

int main(int count,char **values) {
    if (count!=2 && count!=4) return 2;
    (void)post_bytes; // photo_pictures_test.cpp uploads with it.
    port=static_cast<uint16_t>(std::atoi(values[1]));
    if (count==2) {
        for (unsigned ticks;std::cin>>ticks;) {
            requests=0;while (ticks--) poll_phone_subtitles();
            std::cout<<requests<<' '<<phone_catalog.revision()<<std::endl;
        }
        phone_catalog.release();return 0;
    }
    const size_t limit=std::strtoul(values[3],nullptr,10);
    std::vector<char> output(limit+1),response(limit+4097);
    if (!exchange_http("GET",values[2],nullptr,output.data(),output.size(),response.data(),response.size(),limit)) return 1;
    std::fwrite(output.data(),1,std::strlen(output.data()),stdout);return 0;
}
