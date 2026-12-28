from uuid import uuid4
import pytest
from lab.delivery import Ledger
from lab.verify_ledgers import check_db


def test_metadata_rows_and_domain(tmp_path, monkeypatch):
    path = tmp_path / "receiver.db"
    boot = uuid4()
    record = dict(uid=str(uuid4()), role="receiver", policy="split")
    monkeypatch.setattr("lab.delivery.domain", lambda: "monotonic:" + str(boot))
    ledger = Ledger(path, record["uid"], "split", "receiver")
    ledger.store(1, 11)
    rows = ledger.db.execute("select * from received").fetchall()
    ledger.db.close()
    assert check_db(path, record, rows) == boot
    with pytest.raises(ValueError, match="metadata"):
        check_db(path, dict(record, role="sender"), rows)
    with pytest.raises(ValueError, match="disagrees"):
        check_db(path, record, [])
    with pytest.raises(ValueError, match="Missing"):
        check_db(tmp_path / "absent", record, [])
    assert not (tmp_path / "absent").exists()
