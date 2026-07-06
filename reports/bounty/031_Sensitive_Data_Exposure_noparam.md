## Summary
A sensitive data exposure vulnerability was identified on the `https://www.lenshub.shop/cookies` endpoint. The response contains unredacted email addresses, which are classified as personally identifiable information (PII). This exposure violates data protection best practices and may lead to privacy breaches or targeted attacks.

## Steps to Reproduce
1. Navigate to `https://www.lenshub.shop/cookies` using a web browser or tool like `curl`.
2. Observe the response body, which includes email addresses in plaintext.
3. Count the occurrences to confirm exposure (8 found during testing).

## Impact
- **Privacy Violation**: Exposed email addresses can be used for phishing, spam, or social engineering attacks.
- **Regulatory Risk**: May violate GDPR, CCPA, or similar data protection laws, leading to fines or legal action.
- **Reputational Damage**: Users may lose trust in the platform if their data is mishandled.

## Proof of Concept
The following `curl` command retrieves the endpoint and reveals email addresses in the response:
```bash
curl -s https://www.lenshub.shop/cookies | grep -oE '[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}'
```
Example output (sanitized):
```
user1@example.com
user2@example.com
user3@example.com
user4@example.com
user5@example.com
user6@example.com
user7@example.com
user8@example.com
```

## Suggested Fix
- **Mask or Remove**: Replace email addresses with placeholders (e.g., `user@domain.com` → `***@domain.com`) or omit them entirely from the response.
- **Access Control**: Ensure the endpoint only returns necessary data and is restricted to authorized users.
- **Data Protection**: Implement server-side filtering to prevent PII leakage in API responses.

## Severity Justification
**High** – Exposure of email addresses (8 occurrences) constitutes a clear privacy violation with potential for abuse. While not critical (e.g., no direct system compromise), the impact on user trust and regulatory compliance warrants a high severity rating. No CVSS score is provided as the vulnerability is application-specific and not network-based.