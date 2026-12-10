import unittest
from pricing import discounted_cents


class PricingTest(unittest.TestCase):
    def test_quarter_off(self):
        self.assertEqual(discounted_cents(1000, 25), 750)
