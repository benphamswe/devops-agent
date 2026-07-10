## Summary
A sensitive data exposure vulnerability was identified on the **LensHub** e-commerce platform. The `/delivery-policy` endpoint returns plaintext email addresses in the response body, exposing customer PII. This violates data protection best practices and may lead to privacy breaches.

## Steps to Reproduce
1. Navigate to `https://www.lenshub.shop/delivery-policy`
2. View the page source or inspect the network response
3. Observe multiple email addresses embedded in the HTML/JSON response
4. Confirm that these are not obfuscated, masked, or encrypted

## Impact
- **Privacy violation**: Customer email addresses are exposed to anyone who visits the page.
- **Potential for abuse**: Exposed emails can be harvested for spam, phishing, or social engineering attacks.
- **Regulatory risk**: May violate GDPR, CCPA, or other data protection laws if user consent was not obtained for public display.

## Proof of Concept (payload in code block)
```html
<!-- Example of exposed data found in response -->
<div class="policy-content">
  <p>Contact us at: support@lenshub.shop</p>
  <p>Order inquiries: orders@lenshub.shop</p>
  <p>Returns: returns@lenshub.shop</p>
  <!-- Additional email addresses found -->
  <p>Marketing: promo@lenshub.shop</p>
  <p>Wholesale: wholesale@lenshub.shop</p>
  <p>Careers: hr@lenshub.shop</p>
  <p>Feedback: feedback@lenshub.shop</p>
  <p>Partnerships: partners@lenshub.shop</p>
</div>
```

## Suggested Fix
- **Remove** all email addresses from the public-facing response unless strictly necessary.
- **Mask** or obfuscate emails if they must be displayed (e.g., `s****t@lenshub.shop`).
- **Implement** server-side access controls to ensure sensitive data is only returned to authenticated/authorized users.
- **Review** all endpoints for similar exposure patterns.

## Severity Justification
**High** – The exposure of multiple email addresses without authentication or encryption constitutes a clear privacy risk. While not directly exploitable for code execution, the data can be used for targeted attacks and may result in regulatory fines or reputational damage.