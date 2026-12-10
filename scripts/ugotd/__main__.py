"""Entry point: start the poller, then serve HTTP until a signal arrives."""

import signal
import threading
from http.server import ThreadingHTTPServer

from .httpapi import H
from .session import poller, camera_loop, _release_everything
from .state import LOGPATH, PORT, stop_event


def main():
    threading.Thread(target=poller, daemon=True).start()
    threading.Thread(target=camera_loop, daemon=True).start()
    print("log:", LOGPATH)
    print("serving on http://localhost:%d/" % PORT)
    # 0.0.0.0 because the robot fetches audio from this server by URL
    srv = ThreadingHTTPServer(("0.0.0.0", PORT), H)
    srv.daemon_threads = True

    def _bye(signum, frame):
        print("signal %d: shutting down" % signum)
        stop_event.set()
        threading.Thread(target=srv.shutdown, daemon=True).start()

    signal.signal(signal.SIGTERM, _bye)
    signal.signal(signal.SIGINT, _bye)
    try:
        srv.serve_forever()
    finally:
        _release_everything()
        print("stopped")


if __name__ == "__main__":
    main()
