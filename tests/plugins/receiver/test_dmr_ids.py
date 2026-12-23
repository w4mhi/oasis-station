"""Who a DMR radio ID is (plugins/receiver/dmr_ids.py): the operator's files in
data/user/dmr/ only. Made-up IDs and callsigns."""
import os
import zipfile

from oasis.plugins.receiver import dmr_ids as I

RADIOID = ('"No.","Radio ID","Callsign","Name","City","State","Country","Remarks","Call Type","Call Alert"\n'
           '1,"3100001","N0CALL","Ann Example","Town","State","United States","","",""\n'
           '2,"2260001","YO0XYZ","Dan","Town","","Romania","","Private Call",""\n'
           '3,"91","Worldwide","Worldwide","","","","","Group Call",""\n'
           '4,"x","bad","row","","","","","",""\n')


def names(tmp_path):
    where = tmp_path / "user" / "dmr"
    where.mkdir(parents=True)
    return where, I.Names(where=where, dest=tmp_path / "receiver" / I.DB)


def test_no_file_no_names_and_no_database(tmp_path):
    where, n = names(tmp_path)
    assert n.refresh() is True
    assert n.who(3100001) is None and n.talkgroup(91) is None
    assert not (tmp_path / "receiver" / I.DB).exists()


def test_radioid_contacts_give_ids_and_its_group_rows_talkgroups(tmp_path):
    where, n = names(tmp_path)
    (where / "contacts.csv").write_text(RADIOID)
    n.refresh()
    assert n.who(3100001) == {"call": "N0CALL", "name": "Ann", "country": "United States"}   # the first name
    assert n.who(2260001)["call"] == "YO0XYZ"
    assert n.talkgroup(91) == "Worldwide"
    assert n.who(91) is None
    assert n.counts == {"ids": 2, "tgs": 1}


def test_a_zip_as_downloaded_and_a_plain_talkgroup_list(tmp_path):
    where, n = names(tmp_path)
    with zipfile.ZipFile(where / "contacts.zip", "w") as z:
        z.writestr("contacts_ALL.csv", RADIOID)
    tgs = where / "talkgroups.csv"
    tgs.write_text("TG,Name\n31665,Local net\n9,\n")
    os.utime(tgs, (2e9, 2e9))                                  # newer: its names win
    n.refresh()
    assert n.who(3100001)["call"] == "N0CALL"
    assert n.talkgroup(31665) == "Local net"
    assert n.talkgroup(9) is None                              # no name, no row


def test_it_rebuilds_only_when_the_files_change_and_empties_when_they_go(tmp_path):
    where, n = names(tmp_path)
    f = where / "contacts.csv"
    f.write_text(RADIOID)
    assert n.refresh() is True
    assert n.refresh() is False
    again = I.Names(where=where, dest=tmp_path / "receiver" / I.DB)       # a restart: the database is kept
    again.refresh()
    assert again.counts == {"ids": 2, "tgs": 1} and again.who(3100001)
    f.unlink()
    assert n.refresh() is True
    assert n.who(3100001) is None
    assert not (tmp_path / "receiver" / I.DB).exists()


def test_the_dataset_is_present_with_a_file(tmp_path, monkeypatch):
    monkeypatch.setenv("OASIS_USER_DIR", str(tmp_path))
    assert I.status() == {"present": False}
    (tmp_path / "dmr").mkdir()
    (tmp_path / "dmr" / "c.csv").write_text(RADIOID)
    st = I.status()
    assert st["present"] and st["updated_at"] > 0
