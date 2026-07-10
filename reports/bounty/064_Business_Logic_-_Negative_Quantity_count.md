## Summary
The application accepts negative integer values for the `count` parameter during product addition to the cart, allowing an attacker to manipulate order totals, potentially resulting in unauthorized discounts or inventory discrepancies.

## Steps to Reproduce
1. Navigate to `https://www.lenshub.shop/products/5`
2. Intercept the POST request when adding the product to the cart
3. Modify the `count` parameter to `-1`
4. Forward the request
5. Observe that the cart now reflects a negative quantity for the item

## Impact
- An attacker can reduce the total price of an order by adding negative quantities, effectively receiving items for free or generating a credit balance.
- Inventory tracking becomes unreliable, as negative quantities may be interpreted as stock increases.
- In automated checkout flows, this could lead to financial loss and abuse of promotional pricing.

## Proof of Concept
```http
POST /cart/add HTTP/1.1
Host: www.lenshub.shop
Content-Type: application/x-www-form-urlencoded

product_id=5&count=-1
```

## Suggested Fix
Implement strict server-side validation to ensure the `count` parameter is a positive integer. For example:
- Reject any value less than 1
- Use type coercion and range checks (e.g., `intval($count) > 0`)
- Return a 400 Bad Request with an error message if validation fails

## Severity Justification
**High** – This vulnerability directly impacts financial transactions and inventory integrity. It requires no authentication beyond a standard user session and can be exploited with a single crafted request. The potential for automated abuse and direct monetary loss justifies a high severity rating.