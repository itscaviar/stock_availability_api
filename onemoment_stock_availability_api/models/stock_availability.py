# -*- coding: utf-8 -*-
import hmac
import ipaddress

from odoo import api, models
from odoo.tools import config


class OnemomentStockAvailabilityService(models.AbstractModel):
    _name = "onemoment.stock.availability.service"
    _description = "1Moment Stock Availability API Service"

    MAX_EXTERNAL_IDS = 30
    VALID_PRODUCT_MODELS = ("product.template", "product.product")

    CONFIG_API_KEY = "stock_availability_api_key"
    CONFIG_ALLOWED_IPS = "stock_availability_allowed_ips"
    CONFIG_TRUST_X_FORWARDED_FOR = "stock_availability_trust_x_forwarded_for"

    @api.model
    def is_api_key_valid(self, provided_key):
        expected_key = self._get_config_value(self.CONFIG_API_KEY)
        if not expected_key or not provided_key:
            return False
        return hmac.compare_digest(str(provided_key), str(expected_key))

    @api.model
    def get_client_ip(self, httprequest):
        trust_xff = self._get_config_value(
            self.CONFIG_TRUST_X_FORWARDED_FOR
        ).lower()
        if trust_xff in ("1", "true", "yes"):
            forwarded_for = httprequest.headers.get("X-Forwarded-For", "")
            if forwarded_for:
                return forwarded_for.split(",", 1)[0].strip()
        return httprequest.remote_addr or ""

    @api.model
    def is_ip_allowed(self, client_ip):
        allowed_ips = self._parse_list_config(self.CONFIG_ALLOWED_IPS)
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

        domain = [
            ("product_id", "in", product_ids),
            ("location_id.usage", "=", "internal"),
            ("location_id.active", "=", True),
            "|",
            ("company_id", "=", self.env.company.id),
            ("company_id", "=", False),
        ]
        groups = self.env["stock.quant"].sudo().read_group(
            domain,
            ["product_id", "location_id", "quantity:sum", "reserved_quantity:sum"],
            ["product_id", "location_id"],
            lazy=False,
        )

        stock_by_product = {}
        for group in groups:
            quantity = float(group.get("quantity") or 0.0)
            reserved = float(group.get("reserved_quantity") or 0.0)
            product_id = group["product_id"][0]
            location_id, location_name = group["location_id"]
            stock_by_product.setdefault(product_id, []).append({
                "location_id": location_id,
                "location_name": location_name,
                "available_quantity": quantity - reserved,
            })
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
                        "available_quantity": 0.0,
                    },
                )
                location["available_quantity"] += float(row["available_quantity"])

        locations = []
        for location in by_location.values():
            location["available_quantity"] = self._clean_float(
                location["available_quantity"]
            )
            locations.append(location)
        return sorted(locations, key=lambda value: value["location_name"])

    @api.model
    def _get_config_value(self, key):
        return (config.get(key) or "").strip()

    @api.model
    def _parse_list_config(self, key):
        raw_value = self._get_config_value(key)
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
