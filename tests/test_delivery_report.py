import pytest

from lab.delivery_report import reconcile


def test_counts():
    row = dict(
        uid="run",
        target=1,
        order=["durable"],
        block=0,
        fault="link",
        policy="durable",
        temp=42_000,
        onset=1.5,
        restored=2,
    )
    s = dict(
        row, rows=[[1, 1_000_000_000, 2, 2_100_000_000], [2, 1_200_000_000, 1, None]]
    )
    r = dict(row, rows=[[1, 1_000_000_000, 0, 2]])
    result = reconcile(s, r)
    assert (
        result["stored"],
        result["extra_arrivals"],
        result["pending"],
        result["next_ack_ms"],
    ) == (1, 1, 1, 100)
    with pytest.raises(ValueError):
        reconcile(s, dict(r, rows=[]))
    with pytest.raises(ValueError):
        reconcile(s, dict(r, uid="other"))
    with pytest.raises(ValueError, match="timeline"):
        reconcile(s, dict(r, restored=float("nan")))
    with pytest.raises(ValueError, match="sender counters"):
        reconcile(dict(s, rows=[[1, 1_000_000_000, -1, None]]), r)
    with pytest.raises(ValueError, match="receiver counters"):
        reconcile(s, dict(r, rows=[[1, 1_000_000_000, 0, 1.5]]))
