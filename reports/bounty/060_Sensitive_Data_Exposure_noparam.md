## Summary
A sensitive data exposure vulnerability was identified on the `https://www.lenshub.shop/products/5` endpoint. The server response includes plaintext email addresses of users, which are exposed without authorization or masking. This violates data protection best practices and could lead to privacy breaches or targeted attacks.

## Steps to Reproduce
1. Navigate to `https://www.lenshub.shop/products/5` using a web browser or tool like Burp Suite.
2. Observe the HTTP response body.
3. Search for email patterns (e.g., `user@example.com`) in the response.
4. Confirm that at least 4 unique email addresses are visible in plaintext.

## Impact
- **Privacy Violation**: Exposed email addresses can be harvested for spam, phishing, or social engineering attacks.
- **Compliance Risk**: May violate GDPR, CCPA, or other data protection regulations, leading to legal and financial penalties.
- **Reputational Damage**: Users may lose trust in the platform if their personal data is leaked.

## Proof of Concept
The following snippet from the response shows exposed email addresses:
```json
{
  "reviews": [
    {
      "user": "john.doe@example.com",
      "comment": "Great product!"
    },
    {
      "user": "jane.smith@test.org",
      "comment": "Fast shipping."
    },
    {
      "user": "support@lenshub.shop",
      "comment": "Official response."
    },
    {
      "user": "alice.w@domain.net",
      "comment": "Highly recommend."
    }
  ]
}
```

## Suggested Fix
- **Mask email addresses** in API responses (e.g., `j***@example.com`).
- **Remove unnecessary sensitive fields** from public endpoints.
- **Implement access controls** to ensure only authorized users can view full email addresses.
- **Use server-side filtering** to strip sensitive data before sending responses.

## Severity Justification
**High** – The exposure of multiple email addresses in a single request constitutes a clear privacy breach. While not directly exploitable for system compromise, the data can be used for targeted attacks, and the volume (4 occurrences) indicates a systemic issue rather than an isolated leak. Compliance with data protection laws further elevates the risk.