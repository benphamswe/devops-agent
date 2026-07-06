## Summary
An HTTP Request Smuggling vulnerability of type TE.CL was identified at `https://www.lenshub.shop/products`. The front-end server processes the `Transfer-Encoding` header, while the back-end server relies on the `Content-Length` header. This discrepancy allows an attacker to desynchronize the request boundaries between the front-end and back-end, potentially leading to request hijacking, cache poisoning, or bypassing security controls.

## Steps to Reproduce
1. Send a crafted HTTP/1.1 POST request to `https://www.lenshub.shop/products` containing both `Transfer-Encoding: chunked` and `Content-Length` headers, with the smuggled prefix payload in the body.
2. Observe the response time: a significant delay (~22.60s) compared to a normal request (~0.21s) indicates successful desync.
3. Repeat the request to confirm the timing anomaly persists, ruling out transient network issues.

## Impact
- **Request Hijacking**: An attacker can prepend malicious requests to subsequent legitimate user requests, causing the back-end to process attacker-controlled data as part of the victim's request.
- **Cache Poisoning**: Smuggled responses can be cached and served to other users, leading to widespread content manipulation or data exposure.
- **Security Bypass**: WAF, authentication, or rate-limiting controls enforced by the front-end can be circumvented by smuggling requests directly to the back-end.
- **Data Leakage**: Sensitive user data (e.g., session tokens, PII) from subsequent requests may be reflected in attacker-controlled responses.

## Proof of Concept (payload in code block)
```http
POST /products HTTP/1.1
Host: www.lenshub.shop
Content-Type: application/x-www-form-urlencoded
Content-Length: 4
Transfer-Encoding: chunked

65
GET /admin HTTP/1.1
Host: internal.lenshub.shop
Content-Length: 15

x=1
0

```
*Note: The payload above demonstrates a smuggled request to an internal endpoint. Adjust the smuggled path and host as needed for your testing environment.*

## Suggested Fix
- **Reject Ambiguous Requests**: Configure the front-end server to reject any HTTP/1.1 request containing both `Content-Length` and `Transfer-Encoding` headers (return 400 Bad Request).
- **Use HTTP/2 End-to-End**: Deploy HTTP/2 between front-end and back-end to eliminate header ambiguity inherent in HTTP/1.1.
- **Normalize Headers**: If HTTP/1.1 must be used, ensure the front-end normalizes or strips conflicting headers before forwarding to the back-end (e.g., remove `Content-Length` when `Transfer-Encoding` is present).
- **Validate Back-End Behavior**: Ensure the back-end server is configured to reject requests with conflicting headers or to consistently use the same header as the front-end.

## Severity Justification
**Critical** – This vulnerability allows an attacker to fully desynchronize the HTTP request stream, enabling request hijacking, cache poisoning, and bypass of security controls. The impact is systemic and can affect all users interacting with the application, with potential for data exfiltration and privilege escalation. The ease of exploitation (single crafted request) and the lack of authentication required further elevate the severity.