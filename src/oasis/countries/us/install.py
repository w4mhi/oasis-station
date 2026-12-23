"""Install and remove the US pack. Run as root by the worker.

The pack's code and pages ship with oasis; what installing adds is its data:
the FCC licence database for callsign lookup (fcc.py). Where it comes from,
first that applies:

  1. already built, and no refresh asked: kept as it is
  2. the offline bundle's prebuilt copy (bundle/countries/us/fcc.sqlite):
     copied, nothing downloaded
  3. the network: the FCC's l_amat.zip (~160 MB) and GeoNames' US.zip,
     streamed to disk, built, and the downloads deleted

REFRESH on the pack's Setup section runs this same job with refresh set, and
goes straight to 3. The files are handed to the operator (the payload's user):
root runs the job, the operator's web server reads them, and a root-owned
file in data/ is one the operator cannot replace.

Remove keeps the database: it is minutes and 160 MB of download to make again,
and an offline station may not be able to.
"""
import shutil
from pathlib import Path

from oasis.common import paths
from oasis.countries.us import fcc


def _bundled():
    return Path(paths.install_root()) / "bundle" / "countries" / "us" / fcc.DB_NAME


def _download_and_build(ctx, folder):
    free = shutil.disk_usage(folder).free
    if free < fcc.NEEDS_BYTES:
        ctx.step("disk space", ok=False, error=f"{free // (1 << 20)} MB free, {fcc.NEEDS_BYTES // (1 << 20)} MB needed")
        raise RuntimeError("not enough disk space for the FCC database")
    fcc_zip, zip_zip = folder / "l_amat.zip", folder / "US.zip"
    ctx.log(f"downloading {fcc.FCC_URL}")
    fcc.download(fcc.FCC_URL, fcc_zip, ctx.log)
    ctx.log(f"downloading {fcc.ZIP_URL}")
    fcc.download(fcc.ZIP_URL, zip_zip, ctx.log)
    ctx.step("FCC licences and US postal codes downloaded")
    records = fcc.build(fcc_zip, zip_zip, fcc.db_path(), ctx.log)
    for path in (fcc_zip, zip_zip):
        path.unlink(missing_ok=True)
    return records


def build_bundle(dest, log=print):
    """The offline bundle's copy (manifest "bundle"; create-oasis-offline runs it on
    the build machine): the FCC's and GeoNames' files downloaded beside dest, built
    into dest, the downloads deleted."""
    dest = Path(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    fcc_zip, zip_zip = dest.parent / "l_amat.zip", dest.parent / "US.zip"
    try:
        log(f"downloading {fcc.FCC_URL}")
        fcc.download(fcc.FCC_URL, fcc_zip, log)
        log(f"downloading {fcc.ZIP_URL}")
        fcc.download(fcc.ZIP_URL, zip_zip, log)
        return fcc.build(fcc_zip, zip_zip, dest, log)
    finally:
        for path in (fcc_zip, zip_zip):
            path.unlink(missing_ok=True)


def install(ctx):
    payload = getattr(ctx, "payload", {}) or {}
    folder = fcc.data_dir()
    if ctx.dry_run:
        return ctx.step("FCC database (dry run)")
    folder.mkdir(parents=True, exist_ok=True)
    status = fcc.status()
    if status["present"] and not payload.get("refresh"):
        ctx.step(f"FCC database present: {status['records']} licences, built {status['built_at']}")
    elif _bundled().exists() and not payload.get("refresh"):
        shutil.copyfile(_bundled(), fcc.db_path())
        ctx.step(f"FCC database from the offline bundle: {fcc.status()['records']} licences")
    else:
        records = _download_and_build(ctx, folder)
        ctx.step(f"FCC database built: {records} licences")
    user = payload.get("user")
    if user:
        # data/downloads too: made here by root, it stayed root's and the operator could not write in it (.31).
        ctx.run("chown", f"{user}:", str(folder.parent))
        ctx.run("chown", "-R", f"{user}:", str(folder))


def remove(ctx):
    ctx.step("US pack removed; the FCC database is kept (data/downloads/us)")
