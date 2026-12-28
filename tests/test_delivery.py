import pytest

from lab.delivery import Ledger


def test_persistence(tmp_path):
    path = tmp_path / "out.db"
    a = Ledger(path, "one", "durable", "sender")
    a.issue()
    row = a.pending()[0]
    a.db.close()
    b = Ledger(path, "one", "durable", "sender")
    assert b.pending() == [row]
    b.confirm(row[0], row[1] + 1)
    assert b.pending() == [row]
    b.confirm(*row)
    assert not b.pending()
    with pytest.raises(ValueError):
        Ledger(path, "two", "durable", "sender")


def test_duplicate(tmp_path):
    a = Ledger(tmp_path / "in.db", "one", "durable", "receiver")
    a.store(1, 10)
    a.store(1, 10)
    with pytest.raises(ValueError):
        a.store(1, 20)
    assert a.db.execute("select copies from received").fetchall() == [(2,)]
