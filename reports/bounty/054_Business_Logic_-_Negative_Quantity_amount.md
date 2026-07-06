## Summary
The application accepts negative integer values for the `amount` parameter during product addition to cart, leading to business logic abuse. This allows an attacker to manipulate inventory, pricing, or order totals by submitting negative quantities.

## Steps to Reproduce
1. Navigate to `https://www.lenshub.shop/products/1`
2. Intercept the POST request when adding a product to cart
3. Modify the `amount` parameter to `-1`
4. Forward the request
5. Observe that the cart accepts the negative quantity without validation

## Impact
- **Inventory manipulation**: Negative quantities can artificially reduce stock counts or create negative inventory levels, disrupting supply chain logic.
- **Price exploitation**: If price calculations multiply quantity by unit price, negative values can produce negative line totals, potentially reducing the overall order cost or generating credits.
- **Order integrity**: May lead to inconsistent order states, failed payment processing, or data corruption in backend systems.

## Proof of Concept
```http
POST /products/1 HTTP/1.1
Host: www.lenshub.shop
Content-Type: application/x-www-form-urlencoded
Cookie: [session]

amount=-1&product_id=1
```

## Suggested Fix
Implement strict server-side validation to ensure the `amount` parameter is a positive integer. Example in pseudocode:
```
if amount <= 0 or not isinstance(amount, int):
    return 400 Bad Request
```

## Severity Justification
**High** – This vulnerability directly impacts core business logic (pricing, inventory, order processing) and can be exploited without authentication in most cases. It requires no special privileges and can lead to financial loss or data corruption.