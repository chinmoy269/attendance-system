"""Run the development portal on a trusted local network."""
import ipaddress
import os
import socket
import subprocess
import sys
from pathlib import Path


def main():
    if len(sys.argv) > 1:
        address = sys.argv[1]
    else:
        # Determine the preferred network interface without sending data.
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
            try:
                probe.connect(("192.0.2.1", 80))
                address = probe.getsockname()[0]
            except OSError:
                sys.exit("No network interface found. Pass your Wi-Fi IPv4 address as an argument.")
    try:
        ip = ipaddress.IPv4Address(address)
        if not ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_unspecified:
            raise ValueError
    except ValueError:
        sys.exit("Enter your computer's private Wi-Fi IPv4 address, for example 192.168.1.105.")

    env = os.environ.copy()
    env["PYTHONPATH"] = os.pathsep.join(filter(None, [str(Path(__file__).resolve().parent / "backend"), env.get("PYTHONPATH")]))
    env["DJANGO_ALLOWED_HOSTS"] = f"localhost,127.0.0.1,{ip}"
    env["CAMPUS_LAN"] = "1"
    root = Path(__file__).resolve().parent
    print(f"Open http://{ip}:8010/ on your phone on the same Wi-Fi.", flush=True)
    print("Use only on a trusted private network. Press Ctrl+C to stop.", flush=True)
    return subprocess.call(
        [sys.executable, "-m", "waitress", "--listen=0.0.0.0:8010", "--threads=6", "config.wsgi:application"],
        cwd=root, env=env,
    )


if __name__ == "__main__":
    sys.exit(main())
