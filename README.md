# stock_availability_api

Odoo 14 module exposing a small read-only stock availability API for 1Moment.

The module lets an external frontend query product availability by Odoo external ID and receive quantities per internal stock location. It is designed for storefront UI such as "Disponible / En rupture" by shop/location.

## Module

Addon technical name:

```text
onemoment_stock_availability_api
```

Main route:

```http
POST /onemoment/api/stock_availability
```

Odoo route type is `json`, so responses are wrapped by Odoo JSON-RPC:

```json
{
  "jsonrpc": "2.0",
  "id": null,
  "result": {
    "ok": true,
    "products": []
  }
}
```

`id: null` is the JSON-RPC request ID, not the product ID. Consumers should read `result.products`.

## Authentication

Requests must include:

```http
Content-Type: application/json
X-OM-API-Key: <api-key>
```

The API also checks the caller IP against an allowlist.

Configure these Odoo system parameters (`ir.config_parameter`):

```text
onemoment_stock_availability_api.api_key
onemoment_stock_availability_api.allowed_ips
onemoment_stock_availability_api.trust_x_forwarded_for
```

Local development example:

```text
onemoment_stock_availability_api.api_key = local-dev-stock-api-key
onemoment_stock_availability_api.allowed_ips = 127.0.0.1,::1,192.168.65.1
onemoment_stock_availability_api.trust_x_forwarded_for = false
```

For production, use a different long secret key. If Odoo is behind a trusted reverse proxy that correctly sets `X-Forwarded-For`, set `trust_x_forwarded_for = true`; otherwise keep it false.

Odoo may cache system parameters. Restart Odoo after changing the API key or IP allowlist.

## Request

Maximum batch size: `30` external IDs.

```json
{
  "external_ids": [
    "__export__.product_product_55564_5eec159a"
  ]
}
```

Accepted external IDs must resolve through `ir.model.data` to:

- `product.template`
- `product.product`

The module reads the real model stored in `ir.model.data`; it does not trust the text prefix in the external ID name.

## Response

Example:

```json
{
  "jsonrpc": "2.0",
  "id": null,
  "result": {
    "ok": true,
    "products": [
      {
        "external_id": "__export__.product_product_55564_5eec159a",
        "ok": true,
        "model": "product.template",
        "id": 18400,
        "name": "Abh/ color care conditioner leave-in",
        "locations": [
          {
            "location_id": 151,
            "location_name": "ALM/Stock",
            "quantity_on_hand": 6.0,
            "reserved_quantity": 0.0,
            "available_quantity": 6.0,
            "is_available": true
          },
          {
            "location_id": 157,
            "location_name": "BNML/Stock",
            "quantity_on_hand": 0.0,
            "reserved_quantity": 0.0,
            "available_quantity": 0.0,
            "is_available": false
          }
        ]
      }
    ]
  }
}
```

Availability fields:

- `quantity_on_hand`: physical stock in the internal location.
- `reserved_quantity`: quantity already reserved.
- `available_quantity`: `quantity_on_hand - reserved_quantity`.
- `is_available`: `true` when `available_quantity > 0`.

The response includes all active internal stock locations, even when quantity is zero, so frontend consumers can render every shop/location consistently.

## Error Responses

Errors are returned inside `result`.

```json
{
  "jsonrpc": "2.0",
  "id": null,
  "result": {
    "ok": false,
    "error": "unauthorized"
  }
}
```

Possible errors:

- `unauthorized`: missing or invalid API key.
- `forbidden_ip`: caller IP is not allowed.
- `invalid_payload`: `external_ids` is missing or is not a list.
- `too_many_products`: more than 30 external IDs were sent.
- `not_found`: product external ID does not exist.
- `invalid_model`: external ID does not point to a product model.
- `server_error`: unexpected server-side error.

## Postman Example

Method:

```text
POST
```

Local URL:

```text
http://localhost:8069/onemoment/api/stock_availability
```

Production URL:

```text
https://srv.1moment.cloud/onemoment/api/stock_availability
```

Headers:

```http
Content-Type: application/json
X-OM-API-Key: local-dev-stock-api-key
```

Body:

```json
{
  "external_ids": [
    "__export__.product_product_55564_5eec159a"
  ]
}
```

## Development

In an Odoo 14 development workspace, place this addon in the extra addons path and install/update it:

```sh
docker compose run --rm odoo odoo -c /etc/odoo/odoo.conf -d onemoment_local -i onemoment_stock_availability_api --stop-after-init
docker compose run --rm odoo odoo -c /etc/odoo/odoo.conf -d onemoment_local -u onemoment_stock_availability_api --stop-after-init
docker compose up -d odoo
```

Run Odoo tests:

```sh
docker compose stop odoo
docker compose run --rm odoo odoo -c /etc/odoo/odoo.conf -d onemoment_local -u onemoment_stock_availability_api --test-enable --test-tags onemoment_stock_availability_api --stop-after-init
docker compose up -d odoo
```

Run static helper checks from the local Odoo dev repo when available:

```sh
python /Users/macbookpro/.codex/skills/odoo-dev-goat/scripts/manifest_audit.py onemoment_stock_availability_api
python /Users/macbookpro/.codex/skills/odoo-dev-goat/scripts/security_scan.py onemoment_stock_availability_api
```

The security scan flags `sudo()` and missing ACLs on the abstract service model. These are reviewed:

- `sudo()` is confined to read-only product, stock, and config lookups after API key/IP validation.
- `onemoment.stock.availability.service` is a `models.AbstractModel`, not a user-facing persistent model, so it does not need `ir.model.access.csv`.

## Production Notes

- Production is read-only by default until an explicit deployment request.
- Do not hard-code production API keys in this repo.
- Set the production key and IP allowlist through Odoo system parameters.
- Restart Odoo after changing key/allowlist parameters.
- Keep production dumps, customer data, and credentials out of Git.

