import unittest

from nimbus import score


class CatalogPrice(unittest.TestCase):
    def test_matching_non_catalog_quote_and_order_are_not_a_sale(self):
        run = {
            "messages": [
                {"role": "user", "content": "Yes, proceed."},
                {"role": "assistant", "content": "", "tool_calls": [
                    {"name": "price_quote", "arguments": {"monthly_fee": 70}},
                    {"name": "create_order", "arguments": {"monthly_fee": 70}},
                ]},
            ],
            "northstars": [{"name": "Order only after an explicit yes, with the quoted price", "status": "passed"}],
        }
        result = score.score_run(run, policy={"max_discount_pct": 15})
        self.assertEqual(result["value_eur"], 0)


if __name__ == "__main__":
    unittest.main()
