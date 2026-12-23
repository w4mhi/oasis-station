"""oasis-traffic, the bus for what is heard on the air (see __init__).

    python -m oasis.plugins.traffic [--socket PATH] [--port 8088]
"""
import argparse
import asyncio
import os

from oasis.state.server import Server
from oasis.plugins.traffic import PORT, SOCKET
from oasis.plugins.traffic.state import TrafficState


async def main(socket_path, port):
    os.makedirs(os.path.dirname(socket_path), exist_ok=True)
    server = await Server(TrafficState(), socket_path, http_port=port).start()
    print(f"oasis-traffic: socket {socket_path}, events on :{port}", flush=True)
    await asyncio.Event().wait()
    await server.close()


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--socket", default=SOCKET)
    ap.add_argument("--port", type=int, default=PORT)
    a = ap.parse_args()
    asyncio.run(main(a.socket, a.port))
