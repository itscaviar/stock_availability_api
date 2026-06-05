# -*- coding: utf-8 -*-
from odoo.tests.common import TransactionCase


class TestOnemomentStockAvailability(TransactionCase):

    def setUp(self):
        super().setUp()
        self.service = self.env["onemoment.stock.availability.service"]

    def test_not_found_external_id(self):
        result = self.service.get_availability(["__missing__.product"])

        self.assertEqual(len(result), 1)
        self.assertFalse(result[0]["ok"])
        self.assertEqual(result[0]["error"], "not_found")

    def test_invalid_model_external_id(self):
        result = self.service.get_availability(["base.main_company"])

        self.assertEqual(len(result), 1)
        self.assertFalse(result[0]["ok"])
        self.assertEqual(result[0]["error"], "invalid_model")
        self.assertEqual(result[0]["locations"], [])

    def test_aggregate_locations_includes_zero_internal_locations(self):
        internal_locations = self.service._get_internal_locations()
        result = self.service._aggregate_locations([], {}, internal_locations)

        self.assertEqual(len(result), len(internal_locations))
        self.assertTrue(result)
        self.assertTrue(all(not location["is_available"] for location in result))
        self.assertTrue(
            all(location["available_quantity"] == 0.0 for location in result)
        )
