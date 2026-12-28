import pytest

from lab.delivery import Ledger
from lab.recovery_copy import prepare


def test_replay_isolation(tmp_path):
    src = tmp_path / "a.db"
    dest = tmp_path / "b.db"
    db = Ledger(src, "one", "durable", "sender", True)
    db.issue()
    row = db.pending()[0]
    prepare(src, dest, "one", "sender")
    copy = Ledger(dest, "one", "durable", "sender", True)
    copy.confirm(*row)
    assert db.pending() == [row] and not copy.pending()
    copy.db.close()
    db.db.close()
    with pytest.raises(FileExistsError):
        prepare(src, dest, "one", "sender")
    with pytest.raises(ValueError):
        prepare(src, tmp_path / "c.db", "one", "receiver")
