#pragma once
// Bounded, account-free HTTP to the local server on 127.0.0.1:8080. Included
// inside the bridge's anonymous namespace; it never runs on a game thread.
#ifdef IDOLY_DARWIN_BRIDGE
constexpr unsigned monotonic_clock=6;
constexpr int stream_socket=1, send_flags=0;
bool socket_options(int fd) {
    timeval timeout{1,0}; int no_signal=1;
    return !setsockopt(fd,0xffff,0x1006,&timeout,sizeof timeout)
        && !setsockopt(fd,0xffff,0x1005,&timeout,sizeof timeout)
        && !setsockopt(fd,0xffff,0x1022,&no_signal,sizeof no_signal);
}
sockaddr_in server_address() { return {16,2,0x901f,0x0100007f,{0}}; } // Network byte order.
#else
constexpr clockid_t monotonic_clock=CLOCK_MONOTONIC;
constexpr int stream_socket=SOCK_STREAM|SOCK_CLOEXEC, send_flags=MSG_NOSIGNAL;
bool socket_options(int fd) {
    const timeval timeout{1,0};
    return !setsockopt(fd,SOL_SOCKET,SO_RCVTIMEO,&timeout,sizeof timeout)
        && !setsockopt(fd,SOL_SOCKET,SO_SNDTIMEO,&timeout,sizeof timeout);
}
sockaddr_in server_address() {
    sockaddr_in address{};address.sin_family=AF_INET;
    address.sin_port=htons(8080);address.sin_addr.s_addr=htonl(INADDR_LOOPBACK);return address;
}
#endif
double monotonic_seconds() {
    timespec tick{};
    return clock_gettime(monotonic_clock,&tick)==0 ? tick.tv_sec+tick.tv_nsec/1000000000.0 : -1;
}
bool send_all(int fd, const char *data, size_t size) {
    while (size) { long n=send(fd,data,size,send_flags); if (n<=0) return false; data+=n; size-=n; }
    return true;
}
// The caller supplies the buffer for the complete response, headers included.
bool exchange_http(const char *method, const char *path, const char *body, char *output, size_t capacity,
        char *response, size_t response_size, size_t limit) {
    if (capacity<2) return false;
    const double begun=monotonic_seconds(); if (begun<0) return false;
    const int fd=socket(2,stream_socket,0); if (fd<0) return false;
    struct Close { int fd; ~Close() { close(fd); } } guard{fd};
    if (!socket_options(fd)) return false;
    const sockaddr_in address=server_address();
    if (connect(fd,reinterpret_cast<const sockaddr *>(&address),sizeof address)) return false;
    const size_t length=body?std::strlen(body):0;
    char header[384]; int written=std::snprintf(header,sizeof header,
        "%s %s HTTP/1.0\r\nHost: 127.0.0.1:8080\r\nConnection: close\r\n"
        "Content-Type: application/json\r\nContent-Length: %llu\r\n\r\n",method,path,static_cast<unsigned long long>(length));
    if (written<0 || static_cast<size_t>(written)>=sizeof header
            || !send_all(fd,header,written) || (length && !send_all(fd,body,length))) return false;
    // The server uses Content-Length and closes this HTTP/1.0 connection.
    // A bounded whole response also rejects overlong/truncated messages.
    size_t used=0;
    while (used<response_size-1) {
        if (monotonic_seconds()-begun>2) return false;
        long n=recv(fd,response+used,response_size-1-used,0);
        if (n==0) break;
        if (n<0) return false;
        used+=n;
    }
    if (used==response_size-1) return false;
    response[used]=0;
    if (std::strncmp(response,"HTTP/1.0 200 ",13) && std::strncmp(response,"HTTP/1.1 200 ",13)) return false;
    char *separator=strstr(response,"\r\n\r\n"); if (!separator || separator-response>4096) return false;
    char *payload=separator+4; const size_t bytes=response+used-payload;
    if (!bytes || bytes>limit || bytes>=capacity) return false;
    for (size_t i=0;i<bytes;++i) if (!payload[i]) return false;
    // A substring search cannot confuse JSON body fields with headers here.
    *separator=0;
    const char *cl=strstr(response,"\r\nContent-Length: ");
    if (!cl) return false;
    cl+=18;
    size_t declared=0; unsigned digits=0;
    while (*cl>='0'&&*cl<='9') { if (++digits>7) return false; declared=declared*10+(*cl++-'0'); }
    if (!digits || (*cl && (cl[0]!='\r'||cl[1]!='\n')) || declared!=bytes) return false;
    std::memcpy(output,payload,bytes); output[bytes]=0; return true;
}
