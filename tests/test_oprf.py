import random
import unittest

from anchordedup import oprf
from anchordedup.data import generate_book
from anchordedup.fingerprint import AnchoredBucketed
from anchordedup.manipulations import CONFIRMABLE
from anchordedup.oprf import HmacPRF, MultiServerOPRF, OPRFServer


class TestOPRF(unittest.TestCase):
    def test_libsodium_loaded(self):
        major, minor, patch = (int(v) for v in oprf.LIBSODIUM_VERSION.split(".")[:3])
        self.assertGreaterEqual((major, minor, patch), (1, 0, 18))  # ristretto255 API

    def test_oblivious_equals_direct(self):
        srv = OPRFServer()
        for x in [b"", b"a", b"invoice|key|123"]:
            r, b = oprf.blind(x)
            self.assertEqual(oprf.unblind(x, r, srv.evaluate(b)), srv.direct(x))

    def test_blinding_hides_input(self):
        r1, b1 = oprf.blind(b"same")
        r2, b2 = oprf.blind(b"same")
        self.assertNotEqual(b1, b2)  # fresh randomness each time

    def test_rejects_invalid_points(self):
        srv = OPRFServer()
        for bad in [b"\xff" * 32, b"\x00" * 32, b"short"]:
            with self.assertRaises(ValueError):
                srv.evaluate(bad)

    def test_multiserver_matches_joint_key(self):
        ms = MultiServerOPRF.create(3)
        joint = OPRFServer(key=ms.joint_key())
        xs = [b"x1", b"x2"]
        self.assertEqual(ms.evaluate_obliviously(xs), [joint.direct(x) for x in xs])

    def test_single_share_is_not_enough(self):
        ms = MultiServerOPRF.create(2)
        x = b"x"
        self.assertNotEqual(ms.servers[0].direct(x), ms.evaluate_obliviously([x])[0])

    def test_detection_identical_under_oprf_and_hmac(self):
        """Equality structure (and hence every match decision) is PRF-independent."""
        book = generate_book(n_sellers=15, n_buyers=10, n_relations=20, seed=5)[:12]
        rng = random.Random(2)
        scheme = AnchoredBucketed()
        ms, hm = MultiServerOPRF.create(2), HmacPRF()
        for inv in book:
            dup = CONFIRMABLE["All of the above combined"](inv, rng)[0]
            keys = [scheme.canonical(inv).encode()] + [k.encode() for k in scheme.probes(dup)]
            t1, t2 = ms.evaluate_obliviously(keys), hm.evaluate_obliviously(keys)
            self.assertEqual(t1[0] in t1[1:], t2[0] in t2[1:])


if __name__ == "__main__":
    unittest.main()
