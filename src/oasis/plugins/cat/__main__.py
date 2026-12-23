"""oasis-cat: the CAT service's daemon (the cat plugin).

    python3 -m oasis.plugins.cat [--rigctld HOST:PORT] [--port N]

Started by the reconciler before oasis-rigctld, one per radio (oasis-cat@<slot>):
it opens the radio's CAT port (RIG_DEVICE, written by cat-configure) and gives
rigctld a pty at CAT_PTY (sharer.py); it serves on 8094 + SLOT and asks rigctld
on 4532 + SLOT. Stdlib only, on the system Python."""
import argparse
import os
import signal
import sys
import threading

from oasis.plugins.cat import audio, daemon, gateway, models, radio as radiomod, rig, scope as scopemod, sharer as sharermod


def main(argv=None):
    slot = int(os.environ.get("SLOT") or 0)
    ap = argparse.ArgumentParser(prog="oasis-cat")
    ap.add_argument("--rigctld", default=f"127.0.0.1:{rig.port(slot)}")
    ap.add_argument("--port", type=int, default=daemon.port(slot))
    ap.add_argument("--device", default=os.environ.get("DEVICE_ID", ""))
    ap.add_argument("--tty", default=os.environ.get("RIG_DEVICE", ""))
    ap.add_argument("--baud", type=int, default=int(os.environ.get("RIG_BAUD") or 115200))
    ap.add_argument("--pty", default=os.environ.get("CAT_PTY", "/run/oasis-cat/civ"))
    args = ap.parse_args(argv)
    host, _, port = args.rigctld.rpartition(":")
    state = daemon.State(device=args.device)
    stop = threading.Event()
    # The radio (cat-configure's settings): Hamlib's capabilities and OASIS's add-ons for the model.
    rig_model = int(os.environ.get("RIG_MODEL") or 0)
    ptt = os.environ.get("RIG_PTT") or "cat"
    model = models.describe(rig_model, {"civ": os.environ.get("RIG_CIV", ""), "ptt": ptt})
    address = int(model["civ"], 16) if "civ" in model["extras"] else None
    framing = {"serial": os.environ.get("RIG_SERIAL") or "8N1", "handshake": os.environ.get("RIG_HANDSHAKE") or "none"}
    sharer = scope = None
    if args.tty:
        if address:
            sharer = sharermod.Sharer(args.tty, args.pty, args.baud, radio=address,
                                      ptt_line=ptt if ptt in ("rts", "dtr") else None, **framing)
            if "scope" in model["extras"]:
                scope = scopemod.Scope(sharer)
                sharer.on_scope = scope.feed
        else:
            sharer = sharermod.Passthrough(args.tty, args.pty, args.baud, **framing)
        sharer.start()
    gain = int(os.environ["CARD_GAIN"]) if os.environ.get("CARD_GAIN", "").isdigit() else None
    # RX GAIN, live: only where the device has one (a DigiRig's CM108); the next capture keeps it.
    live = {"gain": gain}

    def card_gain(value):
        live["gain"] = value
        audio.set_gain(value)(audio.find_card(args.tty))
    radio = radiomod.Radio(rig.Rig(host, int(port)), sharer if address else None, address=address or 0,
                           model=model, rest=lambda: gateway.resting(args.device), port_owner=sharer,
                           card_gain=card_gain if gain is not None and args.tty else None)
    threading.Thread(target=daemon.poll, args=(state, radio, stop), daemon=True, name="cat-poll").start()
    card = audio.find_card(args.tty) if args.tty else None
    capture = (audio.Capture(lambda: audio.find_card(args.tty), lambda: bool(state.snapshot()["radio"].get("open", True)),
                             pcm=audio.pcm, prepare=lambda n: audio.set_gain(live["gain"])(n)) if args.tty else None)
    server = daemon.Server(state, (daemon.BIND, args.port), radio, capture, scope)
    signal.signal(signal.SIGTERM, lambda *_: (stop.set(), threading.Thread(target=server.shutdown).start()))
    print(f"oasis-cat: {args.device or 'no device'} through rigctld {args.rigctld}, serving :{args.port}, "
          f"sound card {card if card is not None else 'none yet'}", flush=True)
    server.serve_forever()
    radio.rig.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
