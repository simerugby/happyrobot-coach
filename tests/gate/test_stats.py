import math
import unittest

from coach.gate import stats
from coach.gate import mixture_L


class MixtureL(unittest.TestCase):
    def test_formula(self):
        # L = 2^m * B(k+1, m-k+1) (STRATEGY §4)
        for m in range(0, 40):
            for k in range(0, m + 1):
                beta = math.exp(math.lgamma(k + 1) + math.lgamma(m - k + 1) - math.lgamma(m + 2))
                self.assertAlmostEqual(mixture_L(k, m) / (2 ** m * beta), 1.0, places=9)

    def test_known_values(self):
        self.assertEqual(mixture_L(0, 0), 1.0)
        self.assertAlmostEqual(mixture_L(8, 8), 256 / 9)
        self.assertLess(mixture_L(7, 7), 20)
        self.assertGreaterEqual(mixture_L(8, 8), 20)

    def test_symmetric(self):
        for m in range(30):
            for k in range(m + 1):
                self.assertEqual(mixture_L(k, m), mixture_L(m - k, m))

    def test_one_sided_split(self):
        for m in range(30):
            for k in range(m + 1):
                up, harm = stats.mixture_L_up(k, m), stats.mixture_L_harm(k, m)
                self.assertAlmostEqual((up + harm) / (2 * mixture_L(k, m)), 1.0, places=12)
                if 2 * k > m:
                    self.assertGreater(up, harm)

    def test_bad_args(self):
        for k, m in ((-1, 3), (4, 3), (1.0, 3), (True, 3)):
            with self.assertRaises((ValueError, TypeError)):
                mixture_L(k, m)

    def test_huge_m_is_finite_or_inf(self):
        self.assertTrue(mixture_L(2000, 2000) > 1e300)


class SignTest(unittest.TestCase):
    def test_r07_values(self):
        # R07: 9 of 10 improved gives p = 0.021; 10 of 10 gives 0.002
        self.assertAlmostEqual(stats.sign_test_p(9, 1), 0.021484375)
        self.assertAlmostEqual(stats.sign_test_p(10, 0), 0.001953125)
        self.assertEqual(stats.sign_test_p(0, 0), 1.0)
        self.assertEqual(stats.sign_test_p(5, 5), 1.0)


class SignFlipQ95(unittest.TestCase):
    def test_exact(self):
        self.assertEqual(stats.q95_signflip(0), 0)
        # m=10: net = 10 - 2X; P(net <= 4) = P(X >= 3) = 0.945, P(net <= 6) = 0.989
        self.assertEqual(stats.q95_signflip(10), 6)


if __name__ == "__main__":
    unittest.main()
