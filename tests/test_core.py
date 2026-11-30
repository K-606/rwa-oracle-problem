import math
import random
import unittest
from datetime import date, timedelta

from anchordedup.data import OutstandingIndex, generate_book
from anchordedup.fingerprint import AnchoredBucketed, AnchoredExact, ExactHash, KeyFieldHash
from anchordedup.invoice import Invoice
from anchordedup.manipulations import CONFIRMABLE, split2
from anchordedup.normalize import normalize_id, normalize_name, party_key
from anchordedup.oprf import HmacPRF
from anchordedup.registry import RateLimitExceeded, Registry


def sample_invoice(**kw) -> Invoice:
    base = dict(
        invoice_no="AL-2025-00001", seller_name="Altyn Logistics LLP", seller_id="1234 5678 9012",
        buyer_name="Caspian Foods JSC", buyer_id="BIN-987654321098", amount_cents=1_234_567,
        currency="USD", issue_date=date(2025, 3, 3), due_date=date(2025, 4, 2),
        line_items=["Transport services"], uid=1,
    )
    base.update(kw)
    return Invoice(**base)


class TestNormalize(unittest.TestCase):
    def test_ids(self):
        self.assertEqual(normalize_id("1234 5678 9012"), "123456789012")
        self.assertEqual(normalize_id("bin-1234-5678-9012 "), "123456789012")
        self.assertEqual(normalize_id("INV-2025-7"), "INV20257")  # not a scheme label

    def test_names(self):
        self.assertEqual(normalize_name('"ALTYN LOGISTICS", LLP.'), "altyn logistics")
        self.assertEqual(normalize_name("Altyn Logistics TOO"), "altyn logistics")

    def test_party_key_prefers_id(self):
        self.assertEqual(party_key("1234", "X Ltd"), "id:1234")
        self.assertEqual(party_key("", "X Ltd"), "name:x")


class TestBucketLemma(unittest.TestCase):
    """Lemma 1: inside the tolerance envelope a probe always hits."""

    def test_guaranteed_hit_inside_envelope(self):
        rng = random.Random(1)
        for eps, w in [(0.01, 3), (0.02, 7), (0.005, 1)]:
            s = AnchoredBucketed(eps=eps, window_days=w)
            for _ in range(3000):
                a = rng.randint(5_000, 10**9)
                inv = sample_invoice(amount_cents=a)
                # strictly inside: |ln ratio| < ln(1+eps), |dd| < w
                ratio = math.exp(rng.uniform(-0.999, 0.999) * math.log1p(eps))
                dd = rng.randint(-(w - 1), w - 1)
                other = inv.with_(amount_cents=max(1, round(a * ratio)),
                                  due_date=inv.due_date + timedelta(days=dd))
                if abs(math.log(other.amount_cents / a)) >= math.log1p(eps):
                    continue  # rounding pushed it outside; lemma does not apply
                self.assertIn(s.canonical(inv), s.probes(other))

    def test_no_hit_far_outside(self):
        s = AnchoredBucketed(eps=0.01, window_days=3)
        inv = sample_invoice()
        far_amount = inv.with_(amount_cents=round(inv.amount_cents * 1.05))
        far_date = inv.with_(due_date=inv.due_date + timedelta(days=7))
        self.assertNotIn(s.canonical(inv), s.probes(far_amount))
        self.assertNotIn(s.canonical(inv), s.probes(far_date))


class TestSchemesOnManipulations(unittest.TestCase):
    def test_exact_hash_misses_reformat_but_anchored_catches(self):
        rng = random.Random(3)
        inv = sample_invoice()
        dup = CONFIRMABLE["All of the above combined"](inv, rng)[0]
        for scheme, expect in [(ExactHash(), False), (KeyFieldHash(), False),
                               (AnchoredBucketed(), True)]:
            hit = scheme.canonical(inv) in scheme.probes(dup)
            self.assertEqual(hit, expect, scheme.name)

    def test_key_field_catches_reformat_only(self):
        rng = random.Random(4)
        inv = sample_invoice()
        dup = CONFIRMABLE["Reformatted names/IDs/dates"](inv, rng)[0]
        self.assertIn(KeyFieldHash().canonical(inv), KeyFieldHash().probes(dup))
        self.assertIn(AnchoredExact().canonical(inv), AnchoredExact().probes(dup))


class TestRegistry(unittest.TestCase):
    def test_duplicate_flagged_across_lenders(self):
        reg = Registry(AnchoredBucketed(), HmacPRF())
        inv = sample_invoice()
        d1 = reg.submit(inv, "bankA", date(2025, 3, 4))
        d2 = reg.submit(CONFIRMABLE["All of the above combined"](inv, random.Random(9))[0],
                        "bankB", date(2025, 3, 5))
        self.assertFalse(d1.flagged)
        self.assertTrue(d2.duplicate)
        self.assertEqual(d2.matched_lenders, ("bankA",))

    def test_rate_limit(self):
        reg = Registry(AnchoredBucketed(), HmacPRF(), daily_quota=20)
        inv = sample_invoice()
        reg.submit(inv, "bankA", date(2025, 3, 4))      # 9 probe keys (canonical is one of them)
        reg.submit(inv.with_(amount_cents=10**8), "bankA", date(2025, 3, 4))
        with self.assertRaises(RateLimitExceeded):
            reg.submit(inv.with_(amount_cents=10**9), "bankA", date(2025, 3, 4))
        reg.submit(inv.with_(amount_cents=10**9), "bankA", date(2025, 3, 5))  # new day resets

    def test_exposure_check_catches_split(self):
        reg = Registry(AnchoredBucketed(), HmacPRF(), exposure_check=True)
        inv = sample_invoice()
        today = date(2025, 3, 4)
        owed = inv.amount_cents  # buyer confirms it owes exactly this invoice
        self.assertFalse(reg.submit(inv, "bankA", today, owed).flagged)
        half1, half2 = split2(inv, random.Random(0))
        d = reg.submit(half1, "bankB", today, owed)
        self.assertFalse(d.duplicate)          # fingerprint alone cannot see the split
        self.assertTrue(d.exposure_exceeded)   # but the relation is over-financed


class TestData(unittest.TestCase):
    def test_book_and_outstanding(self):
        book = generate_book(n_sellers=30, n_buyers=20, n_relations=60, seed=1)
        self.assertGreater(len(book), 200)
        idx = OutstandingIndex(book)
        inv = book[len(book) // 2]
        self.assertGreaterEqual(idx.outstanding(inv, inv.issue_date), inv.amount_cents)


if __name__ == "__main__":
    unittest.main()
