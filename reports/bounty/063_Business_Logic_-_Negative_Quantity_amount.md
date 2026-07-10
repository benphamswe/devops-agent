## Summary
The application accepts negative integer values for the `amount` parameter during product addition to cart, allowing an attacker to manipulate order totals and potentially cause financial loss or inventory inconsistencies.

## Steps to Reproduce
1. Navigate to `https://www.lenshub.shop/products/5`
2. Intercept the POST request to add the product to cart (e.g., using Burp Suite)
3. Modify the `amount` parameter to `-1`
4. Forward the request
5. Observe that the cart now reflects a negative quantity for the product

## Impact
- An attacker can reduce the total order cost by adding negative quantities, potentially resulting in a negative balance or unauthorized discounts.
- Inventory tracking may be corrupted, leading to stock discrepancies.
- In some cases, this could be chained with other logic flaws to achieve full account takeover or financial fraud.

## Proof of Concept
```http
POST /products/5 HTTP/1.1
Host: www.lenshub.shop
Content-Type: application/x-www-form-urlencoded
Cookie: [session cookie]

amount=-1&product_id=5
```

## Suggested Fix
Implement strict server-side validation to ensure the `amount` parameter is a positive integer. Example in Python:
```python
if not isinstance(amount, int) or amount <= 0:
    return HTTP 400 Bad Request
```
Additionally, enforce client-side validation as a defense-in-depth measure.

## Severity Justification
**High** – This vulnerability allows direct manipulation of order totals and inventory without authentication bypass, leading to potential financial loss and data integrity issues. It does not require advanced exploitation techniques and can be easily automated.