from lab.delivery import Ledger
import pytest


def test_repeated_confirmation_preserves_first_time(tmp_path, monkeypatch):
    s = Ledger(tmp_path / "ledger", "x", "durable", "sender")
    s.issue()
    row = s.pending()[0]
    monkeypatch.setattr("lab.delivery.clock_ns", lambda: 100)
    s.confirm(*row)
    monkeypatch.setattr("lab.delivery.clock_ns", lambda: 200)
    s.confirm(*row)
    assert s.db.execute("select ack from sent").fetchone() == (100,)


def test_distinct_clock_domains(tmp_path, monkeypatch):
    path = tmp_path / "ledger"
    monkeypatch.delenv("PAIRED_MONOTONIC", raising=False)
    s = Ledger(path, "x", "durable", "sender")
    s.issue()
    s.db.close()
    monkeypatch.setenv("PAIRED_MONOTONIC", "1")
    with pytest.raises(ValueError):
        Ledger(path, "x", "durable", "sender")


def test_retry_delay_and_limit():
    from lab.delivery import RetryWindow

    window = RetryWindow()
    window.note(1, 0)
    assert window.due([(1, 10), (2, 20)], 0.5) == [(2, 20)]
    assert window.due([(1, 10)], 1.26) == [(1, 10)]
    assert len(window.due([(i, i) for i in range(100)], 3)) == 16


def test_lease_needs_live_subscription():
    from lab.delivery import RecorderLease

    lease = RecorderLease()
    assert not lease.active(1)
    lease.refresh(2)
    assert lease.active(2.4)
    assert not lease.active(2.6)
    lease.refresh(4)
    lease.reset()
    assert not lease.active(4.01)
