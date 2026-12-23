import sqlite3
import tempfile
from pathlib import Path
import unittest
from uuid import uuid4

from lab.maintenance import evaluate, forecast, scores
from lab.resilience import Budget, database, enqueue, head, outbox, receipt, trace


class ResilienceTests(unittest.TestCase):
    def test_credit_accounting_and_freeze(self):
        b = Budget("scarce")
        b.advance(5)
        self.assertEqual((b.left,b.overflow),(5,19))
        b.left -= 3
        b.used += 3
        b.advance(10.9)
        self.assertEqual(b.left,2)
        self.assertFalse(b.allow(11,False,"adaptive"))
        self.assertTrue(b.allow(11,True,"adaptive"))
        self.assertTrue(b.allow(11,False,"fifo"))
        self.assertFalse(b.allow(14,True,"adaptive"))
        self.assertTrue(b.allow(20,False,"adaptive"))
        b.advance(24)
        self.assertEqual(b.cap+b.generated,b.used+b.left+b.overflow)

    def test_reopen_queue_and_priority(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/"queue.db"
            db = database(path)
            outbox(db)
            enqueue(db,trace(0))
            enqueue(db,trace(39))
            db.close()
            db = database(path)
            self.assertEqual(head(db,"fifo")[0],0)
            self.assertEqual(head(db,"adaptive")[0],39)
            db.close()

    def test_retry_and_invalid_payload(self):
        db = sqlite3.connect(":memory:")
        db.execute("CREATE TABLE receipts(run,n,digest,epoch,body,copies,PRIMARY KEY(run,n))")
        packet = dict(run=str(uuid4()),sample=trace(39))
        self.assertEqual(receipt(db,packet),receipt(db,packet))
        packet["sample"]["alarm"] = False
        with self.assertRaises(ValueError):
            receipt(db,packet)
        self.assertEqual(db.execute("SELECT COUNT(*), SUM(copies) FROM receipts").fetchone(),(1,2))
        db.close()

    def test_alarm_requires_two_consecutive_highs(self):
        self.assertEqual([n for n in range(80) if trace(n)["alarm"]],
                         list(range(39,50))+list(range(63,67)))

    def test_forecast(self):
        self.assertAlmostEqual(forecast(list(range(10))),15)
        with self.assertRaises(ValueError):
            forecast([1])
        result = scores(evaluate())
        self.assertEqual(len(result),8)
        self.assertTrue(any(row["false"] for row in result))
