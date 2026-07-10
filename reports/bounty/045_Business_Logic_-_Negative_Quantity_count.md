## Summary
The application accepts negative integer values for the `count` parameter during product addition to the cart, leading to business logic abuse. This allows an attacker to manipulate cart totals, potentially resulting in negative order values or inventory inconsistencies.

## Steps to Reproduce
1. Navigate to `https://www.lenshub.shop/products/4`
2. Intercept the request adding a product to the cart (e.g., via Burp Suite or browser dev tools)
3. Modify the `count` parameter to `-1`
4. Forward the request
5. Observe that the cart accepts the negative quantity, reducing the total price or item count

## Impact
- **Financial manipulation**: Attackers can reduce order totals to zero or negative amounts, enabling free purchases or credits.
- **Inventory desynchronization**: Negative quantities may corrupt stock tracking, leading to overselling or inaccurate records.
- **Business logic bypass**: Core validation is missing, allowing abuse of pricing, discounts, or promotional logic.

## Proof of Concept
```http
POST /products/4/add-to-cart HTTP/1.1
Host: www.lenshub.shop
Content-Type: application/x-www-form-urlencoded

count=-1&product_id=4
```

## Suggested Fix
Implement strict positive integer validation for the `count` parameter on both client and server side. Example server-side validation in pseudocode:
```
if not isinstance(count, int) or count < 1:
    return HTTP 400 "Invalid quantity"
```

## Severity Justification
**High** – This vulnerability directly impacts financial transactions and inventory integrity without requiring authentication bypass or complex exploitation. The business logic flaw can be weaponized for immediate monetary gain, meeting the criteria for high severity per HackerOne guidelines.