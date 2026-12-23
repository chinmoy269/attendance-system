"""A bounded Waitress backend. The supervisor owns its stdin pipe."""
import logging
import os
import sys
import threading

from waitress.server import create_server


def main():
    os.environ.setdefault("DB_CONNECTION_SECONDS", "180")
    from config.wsgi import application
    from django.conf import settings
    if settings.DATABASES["default"]["ENGINE"].endswith("postgresql"):
        settings.SHARED_THROTTLES = True
    logging.basicConfig(level=logging.ERROR)
    docker = sys.argv[1] == "compose"
    opts = {}
    if docker:
        opts.update(trusted_proxy="*", trusted_proxy_headers={"x-forwarded-for", "x-forwarded-proto"},
                    asyncore_use_poll=True)
    server = create_server(application, host="0.0.0.0" if docker else "127.0.0.1",
                           port=int(sys.argv[2]), threads=4, connection_limit=96,
                           channel_timeout=40, backlog=512, **opts)
    if not docker:
        def parent_watch():
            sys.stdin.buffer.read()
            os._exit(0)
        threading.Thread(target=parent_watch, daemon=True).start()
    print(server.effective_port, flush=True)
    server.run()


if __name__ == "__main__":
    main()
