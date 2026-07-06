## Summary
The application at `https://www.lenshub.shop/products/1` accepts negative integer values for the `qty` parameter during product quantity selection. This business logic flaw allows an attacker to manipulate order totals, potentially resulting in negative charges or inventory inconsistencies.

## Steps to Reproduce
1. Navigate to `https://www.lenshub.shop/products/1`.
2. Add the product to the cart using a quantity of `-1`.
3. Proceed to checkout and observe the order total calculation.
4. Submit the order and verify that the negative quantity is processed without validation errors.

## Impact
An attacker can exploit this vulnerability to:
- Reduce order totals to zero or negative amounts, leading to financial loss for the merchant.
- Manipulate inventory counts, causing stock discrepancies.
- Potentially trigger unintended refunds or credits.

## Proof of Concept (payload in code block)
```http
POST /cart/add HTTP/1.1
Host: www.lenshub.shop
Content-Type: application/x-www-form-urlencoded

product_id=1&qty=-1
```

## Suggested Fix
Implement server-side validation to ensure the `qty` parameter accepts only positive integers (e.g., `qty >= 1`). Reject requests with negative or zero values and return an appropriate error message.

## Severity Justification
**High** – This vulnerability directly impacts financial transactions and inventory management without requiring authentication or complex exploitation. The business logic flaw can be reliably reproduced and has clear monetary implications.