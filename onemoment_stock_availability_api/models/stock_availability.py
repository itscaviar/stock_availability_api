# -*- coding: utf-8 -*-
import hmac
import ipaddress

from odoo import api, models


class OnemomentStockAvailabilityService(models.AbstractModel):
    _name = "onemoment.stock.availability.service"
    _description = "1Moment Stock Availability API Service"

    MAX_EXTERNAL_IDS = 30
    VALID_PRODUCT_MODELS = ("product.template", "product.product")

    PARAM_API_KEY = "onemoment_stock_availability_api.api_key"
    PARAM_ALLOWED_IPS = "onemoment_stock_availability_api.allowed_ips"
    PARAM_TRUST_X_FORWARDED_FOR = (
        "onemoment_stock_availability_api.trust_x_forwarded_for"
    )

    @api.model
    def is_api_key_valid(self, provided_key):
        expected_key = self._get_param(self.PARAM_API_KEY)
        if not expected_key or not provided_key:
            return False
        return hmac.compare_digest(str(provided_key), str(expected_key))

    @api.model
    def get_client_ip(self, httprequest):
        trust_xff = self._get_param(self.PARAM_TRUST_X_FORWARDED_FOR).lower()
        if trust_xff in ("1", "true", "yes"):
            forwarded_for = httprequest.headers.get("X-Forwarded-For", "")
            if forwarded_for:
                return forwarded_for.split(",", 1)[0].strip()
        return httprequest.remote_addr or ""

    @api.model
    def is_ip_allowed(self, client_ip):
        allowed_ips = self._parse_list_param(self.PARAM_ALLOWED_IPS)
        if not allowed_ips or not client_ip:
            return False

        try:
            client_addr = ipaddress.ip_address(client_ip)
        except ValueError:
            return client_ip in allowed_ips

        for allowed_ip in allowed_ips:
            try:
                if client_addr in ipaddress.ip_network(allowed_ip, strict=False):
                    return True
            except ValueError:
                if client_ip == allowed_ip:
                    return True
        return False

    @api.model
    def get_availability(self, external_ids):
        product_refs = [self._resolve_external_id(xmlid) for xmlid in external_ids]

        product_ids = sorted(
            {
                product_id
                for ref in product_refs
                for product_id in ref.get("product_ids", [])
            }
        )
        stock_by_product = self._get_stock_by_product(product_ids)
        internal_locations = self._get_internal_locations()

        products = []
        for ref in product_refs:
            if ref.get("error"):
                products.append({
                    "external_id": ref["external_id"],
                    "ok": False,
                    "error": ref["error"],
                    "locations": [],
                })
                continue

            locations = self._aggregate_locations(
                ref["product_ids"],
                stock_by_product,
                internal_locations,
            )
            products.append({
                "external_id": ref["external_id"],
                "ok": True,
                "model": ref["model"],
                "id": ref["id"],
                "name": ref["name"],
                "locations": locations,
            })
        return products

    @api.model
    def _resolve_external_id(self, external_id):
        ref = {
            "external_id": external_id,
            "error": None,
            "product_ids": [],
        }
        if not isinstance(external_id, str) or "." not in external_id:
            ref["error"] = "not_found"
            return ref

        module, name = external_id.split(".", 1)
        imd = self.env["ir.model.data"].sudo().search(
            [("module", "=", module), ("name", "=", name)],
            limit=1,
        )
        if not imd:
            ref["error"] = "not_found"
            return ref

        if imd.model not in self.VALID_PRODUCT_MODELS:
            ref.update({
                "model": imd.model,
                "id": imd.res_id,
                "error": "invalid_model",
            })
            return ref

        if imd.model == "product.template":
            template = self.env["product.template"].sudo().browse(imd.res_id).exists()
            if not template:
                ref["error"] = "not_found"
                return ref
            ref.update({
                "model": imd.model,
                "id": template.id,
                "name": template.display_name,
                "product_ids": template.product_variant_ids.ids,
            })
            return ref

        product = self.env["product.product"].sudo().browse(imd.res_id).exists()
        if not product:
            ref["error"] = "not_found"
            return ref
        ref.update({
            "model": imd.model,
            "id": product.id,
            "name": product.display_name,
            "product_ids": product.ids,
        })
        return ref

    @api.model
    def _get_stock_by_product(self, product_ids):
        if not product_ids:
            return {}

        company_id = self.env.company.id
        self.env.cr.execute(
            """
            SELECT
                sq.product_id,
                sl.id AS location_id,
                sl.complete_name AS location_name,
                COALESCE(SUM(sq.quantity), 0) AS quantity_on_hand,
                COALESCE(SUM(sq.reserved_quantity), 0) AS reserved_quantity,
                COALESCE(SUM(sq.quantity - sq.reserved_quantity), 0)
                    AS available_quantity
            FROM stock_quant sq
            JOIN stock_location sl ON sl.id = sq.location_id
            WHERE sl.usage = %s
              AND sq.product_id IN %s
              AND (sq.company_id = %s OR sq.company_id IS NULL)
            GROUP BY sq.product_id, sl.id, sl.complete_name
            HAVING COALESCE(SUM(sq.quantity), 0) <> 0
                OR COALESCE(SUM(sq.reserved_quantity), 0) <> 0
            ORDER BY sl.complete_name
            """,
            ("internal", tuple(product_ids), company_id),
        )

        stock_by_product = {}
        for row in self.env.cr.dictfetchall():
            stock_by_product.setdefault(row["product_id"], []).append(row)
        return stock_by_product

    @api.model
    def _get_internal_locations(self):
        locations = self.env["stock.location"].sudo().search(
            [("usage", "=", "internal"), ("active", "=", True)],
            order="complete_name",
        )
        return [
            {
                "location_id": location.id,
                "location_name": location.complete_name,
            }
            for location in locations
        ]

    @api.model
    def _aggregate_locations(self, product_ids, stock_by_product, internal_locations):
        by_location = {
            location["location_id"]: {
                "location_id": location["location_id"],
                "location_name": location["location_name"],
                "quantity_on_hand": 0.0,
                "reserved_quantity": 0.0,
                "available_quantity": 0.0,
            }
            for location in internal_locations
        }
        for product_id in product_ids:
            for row in stock_by_product.get(product_id, []):
                location_id = row["location_id"]
                location = by_location.setdefault(
                    location_id,
                    {
                        "location_id": location_id,
                        "location_name": row["location_name"],
                        "quantity_on_hand": 0.0,
                        "reserved_quantity": 0.0,
                        "available_quantity": 0.0,
                    },
                )
                location["quantity_on_hand"] += float(row["quantity_on_hand"])
                location["reserved_quantity"] += float(row["reserved_quantity"])
                location["available_quantity"] += float(row["available_quantity"])

        locations = []
        for location in by_location.values():
            location["quantity_on_hand"] = self._clean_float(
                location["quantity_on_hand"]
            )
            location["reserved_quantity"] = self._clean_float(
                location["reserved_quantity"]
            )
            location["available_quantity"] = self._clean_float(
                location["available_quantity"]
            )
            location["is_available"] = location["available_quantity"] > 0
            locations.append(location)
        return sorted(locations, key=lambda value: value["location_name"])

    @api.model
    def _get_param(self, key):
        return (
            self.env["ir.config_parameter"].sudo().get_param(key, default="")
            or ""
        ).strip()

    @api.model
    def _parse_list_param(self, key):
        raw_value = self._get_param(key)
        return [
            item.strip()
            for chunk in raw_value.splitlines()
            for item in chunk.split(",")
            if item.strip()
        ]

    @api.model
    def _clean_float(self, value):
        rounded = round(float(value), 6)
        return 0.0 if rounded == -0.0 else rounded
