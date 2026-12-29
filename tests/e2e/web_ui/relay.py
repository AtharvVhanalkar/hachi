"""Works around a fault of WebKit 26.4, which would hide what the web UI does.

When several HTTP chunks of a `fetch` arrive together, that engine gives the page only the first
one, and the others when more arrives. The gateway sends events of the same moment like that,
so an approval request would show up only after its answer. WebKit 27, which the desktop app uses
on macOS 27, and Chromium give the page all of them at once.
"""

from __future__ import annotations

import contextlib
import socket
import threading

_STREAM = b"content-type: text/event-stream"
_END_OF_EVENT = b"\n\n\r\n"
_COMMENT = b"3\r\n:\n\n\r\n"  # A chunk with an empty comment, which every reader of events skips.
_QUIET_SECONDS = 0.1


def start_relay(gateway_port: int) -> socket.socket:
    """Pass connections on to the gateway, and send comments while a stream of events is quiet.

    Close the returned socket to end it.
    """
    listener = socket.create_server(("127.0.0.1", 0), backlog=50)
    threading.Thread(target=_accept, args=(listener, gateway_port), daemon=True).start()
    return listener


def _accept(listener: socket.socket, gateway_port: int) -> None:
    while True:
        try:
            page, _address = listener.accept()
        except OSError:
            return  # The test is over.
        try:
            gateway = socket.create_connection(("127.0.0.1", gateway_port))
        except OSError:
            page.close()  # The gateway is down, which the page notices like this.
            continue
        page.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        for source, target in ((page, gateway), (gateway, page)):
            threading.Thread(target=_pass_on, args=(source, target), daemon=True).start()


def _pass_on(source: socket.socket, target: socket.socket) -> None:
    is_stream = False
    with contextlib.suppress(OSError):
        while True:
            try:
                data = source.recv(65_536)
            except TimeoutError:
                target.sendall(_COMMENT)
                continue
            if not data:
                break
            is_stream = is_stream or _STREAM in data.lower()
            target.sendall(data)
            # Only between two events can a comment stand.
            is_between = is_stream and data.endswith(_END_OF_EVENT)
            source.settimeout(_QUIET_SECONDS if is_between else None)
    for end in (source, target):
        with contextlib.suppress(OSError):
            end.shutdown(socket.SHUT_RDWR)
