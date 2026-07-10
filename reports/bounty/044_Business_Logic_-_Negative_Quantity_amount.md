## Summary
The application fails to validate that the `amount` parameter in the product purchase request is a positive integer. This allows an attacker to submit a negative quantity (e.g., `-1`), which the backend processes without rejection. This business logic flaw can lead to inventory manipulation, financial discrepancies, or unauthorized order adjustments.

## Steps to Reproduce
1. Navigate to `https://www.lenshub.shop/products/4`.
2. Intercept the request to add the product to the cart using a proxy tool (e.g., Burp Suite).
3. Modify the `amount` parameter from a positive value (e.g., `1`) to `-1`.
4. Forward the request and observe that the application accepts the negative quantity without error.
5. Verify the cart or order summary reflects the negative quantity.

## Impact
- **Inventory manipulation**: Negative quantities can artificially reduce stock counts or create negative inventory levels, potentially causing stockouts or system inconsistencies.
- **Financial abuse**: If pricing logic is tied to quantity, negative values may result in order total reductions or credits, enabling attackers to obtain products at no cost or receive refunds without returning items.
- **Data integrity**: Corrupts order and inventory records, leading to downstream errors in reporting, fulfillment, and accounting.

## Proof of Concept
```http
POST /products/4/add-to-cart HTTP/1.1
Host: www.lenshub.shop
Content-Type: application/x-www-form-urlencoded

amount=-1&product_id=4
```

## Suggested Fix
Implement server-side validation to ensure the `amount` parameter is a positive integer. For example:
- Reject requests where `amount <= 0`.
- Use strict type checking and sanitization (e.g., `intval($amount) > 0` in PHP, or `amount > 0` in JavaScript/Node.js).
- Return a clear error message (e.g., "Quantity must be a positive number") and HTTP 400 status.

## Severity Justification
**High** – This vulnerability directly impacts core business logic (inventory and pricing) and can be exploited with minimal effort. While it does not expose sensitive data or allow remote code execution, the potential for financial loss and operational disruption justifies a high severity rating.