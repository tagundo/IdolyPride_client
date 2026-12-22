#pragma once
// Bounded, account-free HTTP to the local server on 127.0.0.1:8080. Included
// inside the bridge's anonymous namespace. Only post_bytes may run on the game
// thread.
#ifdef IDOLY_DARWIN_BRIDGE
constexpr unsigned monotonic_clock=6;
constexpr int stream_socket=1, send_flags=0;
struct pollfd { int fd; short events,revents; };
extern "C" { int *__error();int fcntl(int,int,...);int poll(pollfd *,unsigned,int); }
constexpr short poll_readable=1, poll_writable=4;
int socket_error() { return *__error(); }
bool socket_interrupted(int error) { return error==4; }
bool socket_pending(int error) { return error==35 || error==36 || socket_interrupted(error); } // EAGAIN, EINPROGRESS
bool socket_nonblocking(int fd) { return fcntl(fd,4,4)!=-1; } // F_SETFL, O_NONBLOCK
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
constexpr short poll_readable=POLLIN, poll_writable=POLLOUT;
int socket_error() { return errno; }
bool socket_interrupted(int error) { return error==EINTR; }
bool socket_pending(int error) { return error==EAGAIN || error==EINPROGRESS || socket_interrupted(error); }
bool socket_nonblocking(int fd) { return fcntl(fd,F_SETFL,O_NONBLOCK)!=-1; }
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
unsigned loopback_absences=0; // How often nothing listened. Only the polling thread uses it.
// The caller supplies the buffer for the complete response, headers included.
bool exchange_http(const char *method, const char *path, const char *body, char *output, size_t capacity,
        char *response, size_t response_size, size_t limit) {
    if (capacity<2) return false;
    const double begun=monotonic_seconds(); if (begun<0) return false;
    const int fd=socket(2,stream_socket,0); if (fd<0) return false;
    struct Close { int fd; ~Close() { close(fd); } } guard{fd};
    if (!socket_options(fd)) return false;
    const sockaddr_in address=server_address();
    if (connect(fd,reinterpret_cast<const sockaddr *>(&address),sizeof address)) { ++loopback_absences;return false; }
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
// Uploads one file. The game waits for it, so connecting, sending and the reply
// share one deadline and no single call can pass it. The collector stops the
// game thread with signals, which end a wait early; it then goes on.
bool post_bytes(const char *path,const char *type,const void *data,size_t size,double seconds) {
    const double begun=monotonic_seconds(); if (begun<0) return false;
    const int fd=socket(2,stream_socket,0); if (fd<0) return false;
    struct Close { int fd; ~Close() { close(fd); } } guard{fd};
    if (!socket_options(fd) || !socket_nonblocking(fd)) return false;
    auto wait=[&](short event) {
        for (;;) {
            const double spent=monotonic_seconds()-begun;
            if (!(spent>=0 && spent<seconds)) return false;
            pollfd one{fd,event,0};
            const int count=poll(&one,1,static_cast<int>((seconds-spent)*1000)+1);
            if (count>0) return true; // Also for an error, which the next call reports.
            if (count<0 && !socket_interrupted(socket_error())) return false;
        }
    };
    auto send_part=[&](const char *at,size_t left) {
        while (left) {
            const long count=send(fd,at,left,send_flags);
            if (count>0) { at+=count;left-=static_cast<size_t>(count); }
            else if (count==0 || !socket_pending(socket_error()) || !wait(poll_writable)) return false;
        }
        return true;
    };
    const sockaddr_in address=server_address();
    if (connect(fd,reinterpret_cast<const sockaddr *>(&address),sizeof address)
            && (!socket_pending(socket_error()) || !wait(poll_writable))) return false;
    char header[384]; const int written=std::snprintf(header,sizeof header,
        "POST %s HTTP/1.0\r\nHost: 127.0.0.1:8080\r\nConnection: close\r\n"
        "Content-Type: %s\r\nContent-Length: %llu\r\n\r\n",path,type,static_cast<unsigned long long>(size));
    if (written<0 || static_cast<size_t>(written)>=sizeof header || !send_part(header,static_cast<size_t>(written))
            || !send_part(static_cast<const char *>(data),size)) return false;
    // Only the status matters. The rest is read so that the server can finish.
    char status[14]{}, rest[1024];size_t used=0;
    while (monotonic_seconds()-begun<seconds) {
        const bool head=used<sizeof status-1;
        const long count=recv(fd,head?status+used:rest,head?sizeof status-1-used:sizeof rest,0);
        if (count>0) { if (head) used+=static_cast<size_t>(count); }
        else if (count==0 || !socket_pending(socket_error()) || !wait(poll_readable)) break;
    }
    return !std::strncmp(status,"HTTP/1.0 200 ",13) || !std::strncmp(status,"HTTP/1.1 200 ",13);
}
