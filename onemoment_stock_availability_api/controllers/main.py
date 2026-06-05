# -*- coding: utf-8 -*-
import logging

from odoo import http
from odoo.http import request

_logger = logging.getLogger(__name__)


class OnemomentStockAvailabilityController(http.Controller):

    @http.route(
        "/onemoment/api/stock_availability",
        type="json",
        auth="public",
        methods=["POST"],
        csrf=False,
    )
    def stock_availability(self, external_ids=None, **kwargs):
        service = request.env["onemoment.stock.availability.service"]

        api_key = request.httprequest.headers.get("X-OM-API-Key", "")
        if not service.is_api_key_valid(api_key):
            return {"ok": False, "error": "unauthorized"}

        client_ip = service.get_client_ip(request.httprequest)
        if not service.is_ip_allowed(client_ip):
            return {"ok": False, "error": "forbidden_ip"}

        if external_ids is None:
            external_ids = (request.jsonrequest or {}).get("external_ids")
        if not isinstance(external_ids, list):
            return {"ok": False, "error": "invalid_payload"}

        if len(external_ids) > service.MAX_EXTERNAL_IDS:
            return {
                "ok": False,
                "error": "too_many_products",
                "message": "Maximum %s external_ids per request."
                % service.MAX_EXTERNAL_IDS,
            }

        try:
            products = service.get_availability(external_ids)
        except Exception:
            _logger.exception("Error computing stock availability")
            return {"ok": False, "error": "server_error"}

        return {"ok": True, "products": products}
