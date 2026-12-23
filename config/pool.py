"""Fixed ports shared with Caddy. Restart the container on worker failure."""
import signal
import subprocess
import sys
import time


def main():
    children = []
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    try:
        for port in range(8000, 8005):
            children.append(subprocess.Popen([sys.executable, "-m", "config.worker", "compose", str(port)]))
        while all(child.poll() is None for child in children):
            time.sleep(1)
        sys.exit("WSGI worker exited unexpectedly")
    finally:
        for child in children:
            if child.poll() is None:
                child.terminate()
        for child in children:
            child.wait()


if __name__ == "__main__":
    main()
