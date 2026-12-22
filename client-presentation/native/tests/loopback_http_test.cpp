// The bridge's own transport against a local test server: PORT PATH LIMIT.
#include <arpa/inet.h>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <ctime>
#include <netinet/in.h>
#include <sys/socket.h>
#include <sys/time.h>
#include <unistd.h>
#include <vector>

static uint16_t port;
static int test_connect(int fd,const sockaddr *address,socklen_t size) {
    sockaddr_in value;std::memcpy(&value,address,size);
    if (value.sin_family!=AF_INET || value.sin_port!=htons(8080) || value.sin_addr.s_addr!=htonl(INADDR_LOOPBACK)) std::abort();
    value.sin_port=htons(port);
    return ::connect(fd,reinterpret_cast<sockaddr *>(&value),sizeof value);
}
#define connect test_connect
namespace {
#include "../loopback_http.hpp"
}

int main(int count,char **values) {
    if (count!=4) return 2;
    port=static_cast<uint16_t>(std::atoi(values[1]));
    const size_t limit=std::strtoul(values[3],nullptr,10);
    std::vector<char> output(limit+1),response(limit+4097);
    if (!exchange_http("GET",values[2],nullptr,output.data(),output.size(),response.data(),response.size(),limit)) return 1;
    std::fwrite(output.data(),1,std::strlen(output.data()),stdout);return 0;
}
