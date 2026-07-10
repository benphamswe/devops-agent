## Summary
The application accepts negative integer values for the `quantity` parameter during product addition to the cart, leading to business logic abuse. This allows an attacker to manipulate cart totals, potentially resulting in negative order amounts or inventory inconsistencies.

## Steps to Reproduce
1. Navigate to `https://www.lenshub.shop/products/5`
2. Intercept the "Add to Cart" request using a proxy (e.g., Burp Suite)
3. Modify the `quantity` parameter to `-1`
4. Forward the request
5. Observe that the cart accepts the negative quantity and updates the total accordingly

## Impact
- **Financial manipulation**: An attacker can reduce the total cart value to zero or negative amounts by combining negative and positive quantities, potentially leading to unauthorized discounts or free items.
- **Inventory corruption**: Negative quantities may desynchronize stock counts, causing inventory management issues.
- **Order processing errors**: Negative line items could break downstream payment and fulfillment systems.

## Proof of Concept (payload in code block)
```http
POST /products/5 HTTP/1.1
Host: www.lenshub.shop
Content-Type: application/x-www-form-urlencoded

quantity=-1&product_id=5
```

## Suggested Fix
Implement strict server-side validation to ensure the `quantity` parameter is a positive integer. Example in pseudo-code:
```python
if not isinstance(quantity, int) or quantity <= 0:
    return HTTP 400 Bad Request
```
Additionally, enforce client-side validation as a secondary measure.

## Severity Justification
**High** – This vulnerability directly impacts financial transactions and inventory integrity without requiring authentication bypass or complex exploitation. It can be leveraged to obtain products at manipulated prices, causing direct monetary loss and operational disruption.