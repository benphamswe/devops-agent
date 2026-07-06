## Summary
A sensitive data exposure vulnerability was identified on the `https://www.lenshub.shop` platform. The endpoint `/products/1` returns email addresses in the HTTP response body, exposing user or customer personally identifiable information (PII) without authorization. This violates data protection best practices and may lead to privacy breaches.

## Steps to Reproduce
1. Navigate to `https://www.lenshub.shop/products/1` using any modern web browser or HTTP client (e.g., curl, Burp Suite).
2. Observe the response body for the presence of email addresses.
3. Confirm that at least 4 distinct email addresses are returned in plaintext within the JSON or HTML response.

## Impact
- **Privacy Violation**: Exposure of email addresses can lead to spam, phishing attacks, or targeted social engineering.
- **Regulatory Non-Compliance**: May violate GDPR, CCPA, or other data protection regulations, resulting in legal and financial penalties.
- **Reputational Damage**: Users may lose trust in the platform’s ability to protect their data.

## Proof of Concept (payload in code block)
```http
GET /products/1 HTTP/1.1
Host: www.lenshub.shop
User-Agent: Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36
Accept: application/json, text/plain, */*
```

**Response snippet (sensitive data redacted for report):**
```json
{
  "product_id": 1,
  "name": "Example Lens",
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
      "comment": "Official response"
    },
    {
      "user": "admin@internal.net",
      "comment": "Internal note"
    }
  ]
}
```

## Suggested Fix
- **Mask or remove email addresses** from public API responses. Replace with anonymized identifiers (e.g., `user_12345`).
- **Implement proper access controls** to ensure sensitive data is only returned to authenticated and authorized users.
- **Review all endpoints** for similar exposure and apply data minimization principles.

## Severity Justification
**High** – The exposure of email addresses (4 occurrences) constitutes a clear violation of data protection standards. While not directly leading to account compromise, the leaked PII can be exploited for phishing or enumeration attacks, and may trigger regulatory scrutiny. No authentication is required to access the endpoint, increasing the attack surface.