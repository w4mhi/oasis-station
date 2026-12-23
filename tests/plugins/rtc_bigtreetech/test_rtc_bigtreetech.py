"""The BigTreeTech 7-inch panel's clock (plugins/rtc_bigtreetech): its config.txt
block, the panel's overlay added when missing and never taken away, and the udev
rule beside Debian's that sets the system clock from the chip."""
from oasis.common import features
from oasis.plugins.rtc_bigtreetech import clock, install

STOCK = "dtoverlay=vc4-kms-v3d\nmax_framebuffers=2\n\n[cm4]\notg_mode=1\n\n[all]\nenable_uart=1\n"


def test_the_block_is_ours_once_and_goes_cleanly():
    out, changed = install.add_block(STOCK)
    assert changed and out.count(install.BEGIN) == 1 and install.RTC in out
    assert out[out.index(install.BEGIN):].splitlines()[1] == "[all]"            # never under another section's filter
    assert install.add_block(out) == (out, False)
    back, changed = install.remove_block(out)
    assert changed and back.strip() == STOCK.strip()
    assert install.remove_block(STOCK) == (STOCK, False)


def test_the_panel_overlay_is_added_beside_the_stock_one_when_missing():
    out, changed = install.add_panel(STOCK)
    lines = out.splitlines()
    assert changed and lines[lines.index("dtoverlay=vc4-kms-v3d") + 1] == install.PANEL
    assert install.add_panel(out) == (out, False)                                # once
    custom = "dtoverlay=vc4-kms-v3d\ndtoverlay=vc4-kms-dsi-7inch,dsi0\n"
    assert install.add_panel(custom) == (custom, False)                          # any 7-inch line already there: the operator's
    bare = "[all]\nenable_uart=1\n"
    out, changed = install.add_panel(bare)
    assert changed and out.startswith(install.PANEL + "\n")                      # no stock line: at the top, before any filter
    blocked, _ = install.add_block(out)
    assert install.PANEL in install.remove_block(blocked)[0]                     # remove never takes the screen


def test_no_udev_rule_the_kernel_sets_the_clock_itself():
    # .28, 2026-10-28: the kernel set the system clock from the chip as it registered;
    # 2.317.0's rule (hwclock --hctosys) only failed. Refresh and remove take it away.
    assert not hasattr(install, "UDEV_TEXT")
    assert install.OLD_UDEV_RULE == "/etc/udev/rules.d/85-oasis-rtc.rules"


def test_it_ships_as_a_feature_and_left_the_future_list():
    m = features.manifest("rtc_bigtreetech")
    assert m["reboot"] and m["caution"] and m["group"] == "station" and "util-linux-extra" in m["apt"]
    assert "rtc_bigtreetech" not in [f["id"] for f in features.future()]


def _rtc(root, name, epoch):
    d = root / "class" / "rtc" / "rtc0"
    d.mkdir(parents=True)
    (d / "name").write_text(f"{name}\n")
    if epoch is not None:
        (d / "since_epoch").write_text(f"{epoch}\n")
    return root


def test_the_clock_read_from_sysfs(tmp_path):
    now = 1_800_000_000
    assert clock.read(_rtc(tmp_path, "rtc-pcf8563 10-0051", now - 2), now=lambda: now) == {
        "present": True, "name": "rtc-pcf8563 10-0051", "valid": True, "rtc": now - 2, "offset_s": -2.0}


def test_no_chip_and_a_chip_that_cannot_tell_the_time(tmp_path):
    assert clock.read(tmp_path / "none")["present"] is False
    r = clock.read(_rtc(tmp_path, "rtc-pcf8563 10-0051", None))
    assert r["present"] and not r["valid"] and r["rtc"] is None
