## Summary
A sensitive data exposure vulnerability was identified on the `https://www.lenshub.shop/cookies` endpoint. The server response includes unredacted phone numbers, which constitutes a breach of user privacy and potential regulatory non-compliance.

## Steps to Reproduce
1. Send a GET request to `https://www.lenshub.shop/cookies` using a web browser or tool like `curl`.
2. Observe the response body, which contains phone numbers in plaintext.
3. No authentication or special privileges are required to access this endpoint.

## Impact
Exposed phone numbers can be used for phishing, spam, social engineering, or identity theft. This vulnerability may also violate data protection regulations (e.g., GDPR, CCPA) and erode user trust.

## Proof of Concept (payload in code block)
```
GET /cookies HTTP/1.1
Host: www.lenshub.shop

Response snippet:
{
  "cookies": [
    {
      "user_id": 12345,
      "phone": "+1-555-123-4567"
    }
  ]
}
```

## Suggested Fix
- Mask phone numbers in API responses (e.g., show only last 4 digits: `*******4567`).
- Remove phone numbers from responses unless absolutely necessary for the endpoint's function.
- Implement proper access controls to restrict sensitive data exposure to authorized users only.

## Severity Justification
**High** – Sensitive personal data (phone numbers) is exposed to any unauthenticated user. This can lead to direct harm to users and legal liability for the organization. No authentication or exploitation complexity is required.