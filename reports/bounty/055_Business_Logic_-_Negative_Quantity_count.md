## Summary
The application accepts negative integer values for the `count` parameter during product addition to the cart, leading to business logic abuse. This allows an attacker to manipulate inventory, pricing, or order totals.

## Steps to Reproduce
1. Navigate to `https://www.lenshub.shop/products/1`
2. Intercept the request adding a product to the cart (e.g., via Burp Suite)
3. Modify the `count` parameter to `-1`
4. Forward the request
5. Observe that the cart accepts the negative quantity without validation

## Impact
- **Inventory manipulation**: Negative quantities can reduce stock counts incorrectly or cause out-of-sync inventory.
- **Price manipulation**: If pricing logic multiplies quantity by unit price, negative values may result in negative order totals, enabling fraudulent refunds or free items.
- **Order integrity**: Negative line items can break downstream processing (invoicing, shipping, accounting).

## Proof of Concept (payload in code block)
```
POST /cart/add HTTP/1.1
Host: www.lenshub.shop
Content-Type: application/x-www-form-urlencoded

product_id=1&count=-1
```

## Suggested Fix
Implement strict server-side validation to ensure the `count` parameter is a positive integer (e.g., `count > 0`). Reject requests with non-positive values and return an appropriate error message.

## Severity Justification
**High** – This vulnerability allows direct manipulation of financial and inventory data without authentication bypass. It can lead to significant monetary loss, inventory discrepancies, and automated abuse at scale.