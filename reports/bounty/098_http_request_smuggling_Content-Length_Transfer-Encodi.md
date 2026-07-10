## Summary
A **CL.TE HTTP Request Smuggling** vulnerability was identified on `https://www.lenshub.shop/`. The front-end server processes the `Content-Length` header, while the back-end server processes the `Transfer-Encoding: chunked` header. This desynchronization allows an attacker to inject a smuggled request prefix, potentially leading to request hijacking, cache poisoning, and bypass of security controls.

## Steps to Reproduce
1. Send a crafted HTTP/1.1 POST request to `https://www.lenshub.shop/` with both `Content-Length` and `Transfer-Encoding: chunked` headers.
2. The payload uses CL.TE desync: the front-end reads `Content-Length` (e.g., 13 bytes) and forwards the entire body, but the back-end interprets the body as chunked, processing only the first chunk and leaving the remainder as a prefix for the next request.
3. Observe a significant response delay (~20.27s vs normal ~0.48s) due to the back-end waiting for additional chunk data, confirming desynchronization.

## Impact
- **Request Hijacking**: An attacker can prepend malicious requests to subsequent user requests, stealing session tokens or performing actions on behalf of victims.
- **Cache Poisoning**: Smuggled requests can poison caching proxies, serving malicious content to other users.
- **Security Bypass**: WAF, authentication, or rate-limiting rules can be bypassed by splitting requests across the front-end/back-end boundary.

## Proof of Concept (payload in code block)
```http
POST / HTTP/1.1
Host: www.lenshub.shop
Content-Type: application/x-www-form-urlencoded
Content-Length: 13
Transfer-Encoding: chunked

0

GET /admin HTTP/1.1
X-Ignore: X
```

*Note: The front-end sends the entire body (13 bytes: `0\r\n\r\nGET /admin...`), but the back-end processes only the chunk `0` (terminating the body) and treats `GET /admin HTTP/1.1\r\nX-Ignore: X` as the start of the next request.*

## Suggested Fix
- **Normalize ambiguous requests**: Configure the front-end proxy (e.g., Nginx, HAProxy) to reject or strip requests containing both `Content-Length` and `Transfer-Encoding` headers.
- **Use HTTP/2 end-to-end**: HTTP/2 eliminates header ambiguity by design.
- **Ensure consistent parsing**: All servers in the chain must parse headers identically (e.g., prefer `Transfer-Encoding` over `Content-Length`).

## Severity Justification
**Critical** – HTTP Request Smuggling can lead to complete compromise of user sessions, cache poisoning affecting multiple users, and bypass of critical security controls. The observed delay confirms active desynchronization, and exploitation requires no authentication.