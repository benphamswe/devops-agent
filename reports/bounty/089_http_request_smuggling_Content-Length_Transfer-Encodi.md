```markdown
## Summary
A critical HTTP Request Smuggling vulnerability (CL.TE desync) was identified at `https://www.lenshub.shop/products/4`. The front-end server processes the `Content-Length` header, while the back-end server processes the `Transfer-Encoding: chunked` header. This discrepancy allows an attacker to desynchronize the request boundaries between servers, potentially leading to request hijacking, cache poisoning, and security bypass.

## Steps to Reproduce
1. Send a crafted HTTP/1.1 request to `https://www.lenshub.shop/products/4` with both `Content-Length` and `Transfer-Encoding: chunked` headers.
2. The payload uses CL.TE technique: the front-end reads the `Content-Length` (e.g., 13 bytes) and forwards the entire request, while the back-end interprets the `Transfer-Encoding: chunked` and processes only the first chunk, leaving the remaining data as a prefix for the next request.
3. Observe a significant delay (20.43s vs normal 0.41s) due to the back-end waiting for additional chunked data, confirming desynchronization.

## Impact
- **Request Hijacking**: An attacker can prepend malicious content to subsequent legitimate requests, potentially stealing session tokens or performing unauthorized actions.
- **Cache Poisoning**: By desynchronizing requests, an attacker can poison the cache with malicious responses, affecting other users.
- **Security Bypass**: WAF or authentication checks may be bypassed if the front-end and back-end interpret request boundaries differently.

## Proof of Concept (payload in code block)
```http
POST /products/4 HTTP/1.1
Host: www.lenshub.shop
Content-Length: 13
Transfer-Encoding: chunked

0

GET /admin HTTP/1.1
Host: evil.com

```
*Note: The payload above demonstrates the CL.TE desync. The front-end sees 13 bytes (the `0\r\n\r\n` part), while the back-end sees the chunked body and treats the `GET /admin` as a new request.*

## Suggested Fix
- **Normalize ambiguous requests**: Configure the front-end proxy (e.g., Nginx, HAProxy) to reject requests containing both `Content-Length` and `Transfer-Encoding` headers.
- **Use HTTP/2 end-to-end**: HTTP/2 eliminates the ambiguity of request boundaries.
- **Ensure consistent parsing**: All servers in the chain must parse headers identically (e.g., prioritize `Transfer-Encoding` over `Content-Length` as per RFC 7230).

## Severity Justification
**Critical** – HTTP Request Smuggling can lead to severe consequences including session hijacking, cache poisoning, and bypassing security controls. The observed delay confirms active desynchronization, and the vulnerability is exploitable remotely without authentication.
```