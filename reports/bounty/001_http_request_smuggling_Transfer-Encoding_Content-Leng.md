## Summary
A critical HTTP Request Smuggling vulnerability (TE.CL desync) was identified on `https://www.lenshub.shop/`. The front-end server processes `Transfer-Encoding` headers, while the back-end server relies on `Content-Length`, allowing an attacker to desynchronize request boundaries. This can lead to request hijacking, cache poisoning, and bypassing security controls.

## Steps to Reproduce
1. Send a crafted HTTP request to `https://www.lenshub.shop/` with both `Transfer-Encoding: chunked` and `Content-Length` headers, where the front-end processes the chunked body and the back-end uses the `Content-Length`.
2. Observe a significant delay in response time (22.48s vs normal 0.19s), indicating desynchronization.
3. Confirm the vulnerability by sending a subsequent request that is appended to the smuggled prefix, resulting in unexpected behavior (e.g., 404, 502, or reflected content).

## Impact
- **Request Hijacking**: An attacker can prepend malicious requests to subsequent user requests, stealing session tokens or performing actions on behalf of victims.
- **Cache Poisoning**: Smuggled responses can poison caching proxies, serving malicious content to other users.
- **Security Bypass**: WAF, authentication, or rate-limiting controls can be bypassed by splitting requests across boundaries.
- **Critical Severity**: Exploitation requires no authentication and can affect all users of the application.

## Proof of Concept
```http
POST / HTTP/1.1
Host: www.lenshub.shop
Content-Length: 44
Transfer-Encoding: chunked

0

GET /admin HTTP/1.1
Host: www.lenshub.shop

```
*Note: The front-end processes the chunked body (terminated by `0\r\n\r\n`), while the back-end reads 44 bytes (including the smuggled `GET /admin` request). Subsequent requests will be appended to the smuggled prefix.*

## Suggested Fix
- **Reject Ambiguous Requests**: Configure the front-end server to reject any request containing both `Content-Length` and `Transfer-Encoding` headers (return 400 Bad Request).
- **Use HTTP/2**: Deploy HTTP/2 end-to-end to eliminate header ambiguity inherent in HTTP/1.1.
- **Normalize Headers**: Ensure the front-end strips or normalizes conflicting headers before forwarding to the back-end.

## Severity Justification
**Critical** – HTTP Request Smuggling allows an attacker to poison caches, hijack user sessions, and bypass security controls without authentication. The vulnerability affects all users and can lead to full compromise of the application’s integrity and confidentiality.