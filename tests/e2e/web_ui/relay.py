"""Works around a fault of Playwright's WebKit, which would hide what the web UI does.

That build (WebKit 26.4) gives the page only the first of the HTTP chunks that arrive together,
and the others when more arrives. The gateway sends events of the same moment like that, so an
approval request would show up only after its answer. The webview of the desktop app shows them
at once, as Chromium does.
"""

from __future__ import annotations

import contextlib
import re
import socket
import threading
import time

_END_OF_EVENT = re.compile(rb"(?<=\n\n\r\n)")
_GAP_SECONDS = 0.01


def start_relay(gateway_port: int) -> socket.socket:
    """Pass connections on to the gateway, and send each of its events on its own.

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
    with contextlib.suppress(OSError):
        while data := source.recv(65_536):
            for number, part in enumerate(filter(None, _END_OF_EVENT.split(data))):
                if number:
                    time.sleep(_GAP_SECONDS)
                target.sendall(part)
    for end in (source, target):
        with contextlib.suppress(OSError):
            end.shutdown(socket.SHUT_RDWR)
