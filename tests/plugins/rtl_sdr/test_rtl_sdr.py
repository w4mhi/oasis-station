"""RTL-SDR support keeps the kernel's DVB-T driver off the dongles."""
from oasis.plugins.rtl_sdr import install


class Ctx:
    dry_run = False
    manifest = {"apt": ["rtl-sdr"]}

    def __init__(self):
        self.files, self.removed, self.ran, self.steps = {}, [], [], []

    def apt_install(self):
        pass

    def step(self, text, ok=True, error=None):
        self.steps.append(text)

    def write_root_file(self, dest, content, mode=0o644):
        self.files[dest] = content

    def remove_file(self, path):
        self.removed.append(path)

    def run(self, *argv, check=True, **kw):
        self.ran.append(argv)

    def install_helper(self, name):
        self.files[f"helper:{name}"] = name


def test_install_blacklists_and_unloads_the_dvb_driver(monkeypatch):
    monkeypatch.setattr(install.shutil, "which", lambda b: "/usr/bin/" + b)
    ctx = Ctx()
    install.install(ctx)
    text = ctx.files[install.BLACKLIST]
    for mod in ("dvb_usb_rtl28xxu", "rtl2832_sdr", "rtl2832", "rtl2830"):
        assert f"blacklist {mod}\n" in text
    # Users first: rtl2832_sdr holds dvb_usb_rtl28xxu, which holds rtl2832 (.46, 2026-10-05).
    assert [a[2] for a in ctx.ran if a[:2] == ("modprobe", "-r")] == \
        ["rtl2832_sdr", "dvb_usb_rtl28xxu", "rtl2832", "rtl2830"]


def test_refresh_writes_the_file_and_unloads_nothing():
    ctx = Ctx()
    install.refresh(ctx)
    assert install.BLACKLIST in ctx.files and ctx.ran == []
    assert ctx.files["helper:rtl-sdr-rename"]


def test_remove_takes_the_blacklist_away():
    ctx = Ctx()
    install.remove(ctx)
    assert ctx.removed[0] == install.BLACKLIST and ctx.removed[1].endswith("/rtl-sdr-rename")
