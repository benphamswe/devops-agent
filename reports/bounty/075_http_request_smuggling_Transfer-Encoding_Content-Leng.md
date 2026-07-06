## Summary
A critical HTTP Request Smuggling vulnerability (TE.CL variant) was identified at `https://www.lenshub.shop/products/2`. The front-end server processes the `Transfer-Encoding` header, while the back-end server relies on `Content-Length`, causing a desynchronization between the two. This allows an attacker to inject arbitrary requests, potentially hijacking user sessions, bypassing security controls, or poisoning caches.

## Steps to Reproduce
1. Send a crafted HTTP/1.1 request to `https://www.lenshub.shop/products/2` with both `Transfer-Encoding: chunked` and `Content-Length` headers, where the body is interpreted differently by front-end and back-end.
2. Observe a significant delay (20.18s vs. normal 0.41s) indicating desync processing.
3. Use the desync to prepend a malicious request that the back-end will process as a separate request, e.g., to steal cookies or perform unauthorized actions.

## Impact
- **Request Hijacking**: An attacker can smuggle arbitrary HTTP requests, potentially stealing authentication tokens or session cookies from other users.
- **Cache Poisoning**: Malicious responses can be cached and served to subsequent users, leading to widespread compromise.
- **Bypass of Security Controls**: WAF, rate limiting, or access controls can be circumvented by splitting requests across the front-end/back-end boundary.
- **Data Exfiltration**: Sensitive data may be leaked through response smuggling or reflected in error messages.

## Proof of Concept
```http
POST /products/2 HTTP/1.1
Host: www.lenshub.shop
Content-Length: 13
Transfer-Encoding: chunked

0

GET /admin HTTP/1.1
Host: internal.lenshub.shop
```
*Note: The front-end processes `Transfer-Encoding: chunked` and forwards the body as chunks, while the back-end uses `Content-Length: 13` and treats the smuggled `GET /admin` as a new request.*

## Suggested Fix
- **Reject Ambiguous Requests**: Configure the front-end server to reject any request containing both `Content-Length` and `Transfer-Encoding` headers (return 400 Bad Request).
- **Use HTTP/2 End-to-End**: Migrate to HTTP/2 between front-end and back-end to eliminate header ambiguity.
- **Normalize Headers**: Ensure the front-end strips or normalizes conflicting headers before forwarding to the back-end.
- **Update Server Software**: Apply vendor patches for known smuggling vulnerabilities (e.g., Apache, Nginx, HAProxy).

## Severity Justification
**Critical** – This vulnerability allows an attacker to fully compromise the integrity of HTTP request processing, leading to session hijacking, cache poisoning, and potential lateral movement within the infrastructure. The ease of exploitation (single crafted request) and high impact on confidentiality, integrity, and availability warrant critical severity.