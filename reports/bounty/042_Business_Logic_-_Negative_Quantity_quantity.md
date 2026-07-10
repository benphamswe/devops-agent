## Summary
The application at `https://www.lenshub.shop/products/4` accepts negative integer values for the `quantity` parameter during product addition to cart. This business logic flaw allows an attacker to manipulate order totals, potentially resulting in negative order amounts or inventory inconsistencies.

## Steps to Reproduce
1. Navigate to `https://www.lenshub.shop/products/4`
2. Intercept the "Add to Cart" request using a proxy (e.g., Burp Suite)
3. Modify the `quantity` parameter to `-1`
4. Forward the request
5. Observe that the cart accepts the negative quantity, updating the total price accordingly

## Impact
- **Financial manipulation**: An attacker can reduce order totals to zero or negative values by combining negative and positive quantities, potentially receiving items for free or generating credits.
- **Inventory corruption**: Negative quantities may decrement inventory counters below zero, causing stock level inaccuracies and denial of service for legitimate users.
- **Accounting discrepancies**: Negative line items can break downstream payment processing, invoicing, or refund logic.

## Proof of Concept
```http
POST /products/4 HTTP/1.1
Host: www.lenshub.shop
Content-Type: application/x-www-form-urlencoded

product_id=4&quantity=-1
```

Response snippet (truncated):
```json
{
  "cart": {
    "items": [
      {
        "product_id": 4,
        "quantity": -1,
        "price": -29.99
      }
    ],
    "total": -29.99
  }
}
```

## Suggested Fix
Implement server-side validation to ensure the `quantity` parameter is a positive integer greater than zero. Example in pseudocode:
```
if quantity <= 0 or not isinstance(quantity, int):
    return 400 Bad Request
```

## Severity Justification
**High** – This vulnerability directly impacts financial transactions and inventory integrity without requiring authentication or complex exploitation. An attacker can abuse this to obtain products at no cost or disrupt business operations, meeting the criteria for high-severity business logic flaws under common bug bounty programs.