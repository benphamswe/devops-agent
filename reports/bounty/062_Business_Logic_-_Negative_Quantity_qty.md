## Summary
The application accepts negative quantity values for product orders, allowing an attacker to manipulate the total price downward or generate negative order totals. This business logic flaw can lead to inventory discrepancies, financial loss, and abuse of promotional or discount systems.

## Steps to Reproduce
1. Navigate to `https://www.lenshub.shop/products/5`
2. Add the product to the cart
3. Intercept the request (e.g., using Burp Suite) and modify the `qty` parameter to `-1`
4. Submit the request
5. Observe that the cart accepts the negative quantity and adjusts the total price accordingly (e.g., reduces total by the price of one item)

## Impact
- **Financial Loss**: An attacker can reduce the total order cost to zero or negative values, potentially receiving items for free or generating credits.
- **Inventory Manipulation**: Negative quantities can corrupt inventory counts, leading to overselling or stock inconsistencies.
- **Abuse of Promotions**: Discounts or free shipping thresholds can be bypassed by manipulating quantities.

## Proof of Concept
```http
POST /cart/add HTTP/1.1
Host: www.lenshub.shop
Content-Type: application/x-www-form-urlencoded

product_id=5&qty=-1
```

Response snippet (cart total reduced):
```json
{
  "cart_total": -29.99,
  "items": [
    {
      "product_id": 5,
      "qty": -1,
      "price": 29.99
    }
  ]
}
```

## Suggested Fix
Implement strict positive integer validation for the `qty` parameter on both client and server side. Ensure that only values >= 1 are accepted. Example server-side validation in PHP:
```php
$qty = filter_input(INPUT_POST, 'qty', FILTER_VALIDATE_INT, ['options' => ['min_range' => 1]]);
if ($qty === false) {
    // reject request
}
```

## Severity Justification
**High** – This vulnerability directly impacts financial transactions and inventory integrity without requiring authentication or complex exploitation. An attacker can cause immediate monetary loss and operational disruption. No CVSS score is provided as this is a business logic flaw, but the real-world impact aligns with a high-severity classification.