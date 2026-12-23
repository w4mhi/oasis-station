"""oasis-state: run the state service.

    python -m oasis.state [--socket PATH] [--port 8087]

Runs as the operator. The socket's folder (/run/oasis) is made by systemd
(RuntimeDirectory=oasis); state.db is the station's (OASIS_DATA_DIR).
"""
import argparse
import asyncio
import sys

from oasis.common import db, status
from oasis.state import client, jobs, updates, version
from oasis.state.core import State
from oasis.state.reconciler import Reconciler
from oasis.state.server import Server

PORT = 8087


async def run(socket_path, port):
    conn = db.connect()
    server = await Server(State(conn), socket_path, http_port=port, sampler=status.snapshot,
                          sample_s=status.SAMPLE_S, reconciler=Reconciler, tasks=[jobs.watch, version.watch, updates.watch]).start()
    print(f"oasis-state: socket {socket_path}, events on :{port}", flush=True)
    try:
        await asyncio.Event().wait()
    finally:
        await server.close()
        conn.close()


def main(argv=None):
    ap = argparse.ArgumentParser(prog="oasis-state", description=__doc__.split("\n\n")[0])
    ap.add_argument("--socket", default=client.socket_path())
    ap.add_argument("--port", type=int, default=PORT)
    args = ap.parse_args(argv)
    try:
        asyncio.run(run(args.socket, args.port))
    except KeyboardInterrupt:
        return 0


if __name__ == "__main__":
    sys.exit(main())
