# The server of the apps for a NAS or any computer that is always on. docs/nas-server.md is the guide.
# It holds no game data: that comes from the app file which the person puts into /data.
FROM docker.io/library/golang:1.27.3-bookworm AS live
RUN apt-get update && apt-get install -y --no-install-recommends python3-minimal
COPY native-live-engine /live
# Built for the machine at hand: the script of the apps makes a Linux library for amd64 only.
RUN python3 /live/scripts/build.py --verify-only
RUN cd /live && CGO_ENABLED=1 go build -mod=readonly -buildvcs=false -trimpath -buildmode=c-shared -ldflags="-s -w" -o /out/libidoly_live.so ./cmd/livebridge

FROM docker.io/library/python:3.13-slim-bookworm
# The versions of uv.lock.
RUN pip install --no-cache-dir protobuf==7.36.2 pycryptodome==4.4.0 googleapis-common-protos==1.76.0 h2==4.4.1 hpack==4.2.0 hyperframe==6.1.0
COPY LICENSE NOTICE /app/
COPY src/idoly_local /app/src/idoly_local
COPY ios-unified/web /app/ios-unified/web
COPY docker/server.py docker/nas.js docker/nas.css /app/docker/
COPY --from=live /out/libidoly_live.so /app/docker/
COPY native-live-engine/LICENSE native-live-engine/NOTICE native-live-engine/third-party-licenses /app/licenses/native-live-engine/
ENV PYTHONPATH=/app/src PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 IDOLY_DATA=/data
VOLUME /data
EXPOSE 8090
CMD ["python3", "/app/docker/server.py"]
