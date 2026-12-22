"""Small pictures and a game client for the photo tests. Not a test module."""
from __future__ import annotations

from contextlib import contextmanager
import http.client
import struct
import threading

from idoly_local.assets import create_asset_server
from idoly_local.photo_store import ROUTE, PictureFiles

from feature_kit import Kit

JPEG = {"Content-Type": "image/jpeg"}


def jpeg(width=64, height=36, fill=b"a"):
    """A complete JPEG header around bytes that no test decodes."""
    frame = b"\xff\xc0" + struct.pack(">HBHHB", 11, 8, height, width, 1) + b"\x01\x11\x00"
    return (b"\xff\xd8\xff\xe0\x00\x10JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00" + frame
            + b"\xff\xda\x00\x08\x01\x01\x00\x00?\x00" + fill * 40 + b"\xff\xd9")


def pictures(kit, root=None, **options):
    """The picture files of a kit's account, as app_runtime makes them."""
    return PictureFiles(root if root is not None else kit.master.parent, kit.state, kit.schema, "player",
                        kit.media_mode, **options)


def photo_kit(tmp_path, *, asked=True, **options):
    """A kit whose game client can save pictures."""
    kit = Kit(tmp_path, **options)
    kit.runtime.photo_pictures = pictures(kit)
    if asked:
        kit.runtime.photo_pictures.ask()
    kit.reopen()
    return kit


def upload(kit, *names, fill=b"a"):
    for name in names:
        for part in (name, name + "_t"):
            assert kit.runtime.photo_pictures.receive(part, jpeg(fill=fill))[0] == 200


@contextmanager
def server(files, tmp_path):
    """The real asset server with a picture route; yields ``send(method, path, body, headers)``."""
    listener = create_asset_server("127.0.0.1", 0, tmp_path)
    listener.photo_pictures = files
    thread = threading.Thread(target=listener.serve_forever, daemon=True)
    thread.start()

    def send(method, path="", body=None, headers=None):
        connection = http.client.HTTPConnection("127.0.0.1", listener.server_address[1], timeout=5)
        try:
            connection.putrequest(method, ROUTE + path)
            sent = {"Content-Length": str(len(body))} if body is not None else {}
            for name, value in {**sent, **(headers or {})}.items():
                if value is not None:
                    connection.putheader(name, value)
            connection.endheaders(body)
            reply = connection.getresponse()
            return reply.status, reply.read(), dict(reply.getheaders())
        finally:
            connection.close()

    try:
        send.address = listener.server_address[:2]
        yield send
    finally:
        listener.shutdown()
        listener.server_close()
        thread.join(5)
