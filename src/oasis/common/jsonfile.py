"""JSON files written whole and atomically (the receiver's memory banks, the
weather watch's settings). Stdlib only: daemons on the system Python use it."""
import json
import os
import tempfile


def write_json(path, data, indent=2, trailing_newline=True, mode=None):
    """Atomically replace `path` with `data` as JSON. Creates parent dirs.

    The file stays 0600 (mkstemp's mode, kept by os.replace) unless `mode`
    widens it; only a file shared between two users should ask.
    """
    directory = os.path.dirname(path) or "."
    os.makedirs(directory, exist_ok=True)
    prefix = "." + os.path.basename(path) + "."
    fd, tmp = tempfile.mkstemp(dir=directory, prefix=prefix, suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(data, fh, indent=indent)
            if trailing_newline:
                fh.write("\n")
            fh.flush()
            os.fsync(fh.fileno())      # survive a power cut mid-write
        if mode is not None:
            os.chmod(tmp, mode)        # before the replace: never live at the old mode
        os.replace(tmp, path)          # atomic on the same filesystem
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def read_json(path, default=None, strict=False):
    """Parse `path`, or return `default` ({} unless given).

    A missing file is always the default (a fresh install). `strict=True`
    re-raises when an existing file cannot be read, so a read-modify-write
    caller never overwrites content it never saw.
    """
    default = {} if default is None else default
    try:
        with open(path, "r", encoding="utf-8") as fh:
            return json.load(fh) or default
    except FileNotFoundError:
        return default
    except (OSError, ValueError):
        if strict:
            raise
        return default
