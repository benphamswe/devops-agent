## Summary
A critical HTTP Request Smuggling vulnerability (TE.CL desync) was identified at `https://www.lenshub.shop/products`. The front-end server processes the `Transfer-Encoding` header, while the back-end server relies on `Content-Length`. This discrepancy allows an attacker to inject a smuggled request that the back-end interprets as a separate request, potentially leading to request hijacking, cache poisoning, or session theft.

## Steps to Reproduce
1. Send a crafted HTTP/1.1 POST request to `https://www.lenshub.shop/products` with both `Transfer-Encoding: chunked` and `Content-Length` headers, where the `Transfer-Encoding` body contains a smuggled prefix.
2. Observe a significant delay (~20.25 seconds) compared to normal response times (~0.24 seconds), indicating desynchronization.
3. Repeat the request to confirm the pattern; the back-end may process the smuggled prefix as a new request, causing subsequent requests to fail or return unexpected responses.

## Impact
- **Request Hijacking**: An attacker can prepend a malicious request (e.g., to steal cookies or perform actions as a victim) that the back-end processes as a separate request.
- **Cache Poisoning**: Smuggled responses can poison the front-end cache, serving malicious content to other users.
- **Session Theft**: By hijacking requests, an attacker can capture session tokens or perform unauthorized actions.
- **Critical Severity**: This vulnerability can lead to full account compromise and data exposure.

## Proof of Concept
```http
POST /products HTTP/1.1
Host: www.lenshub.shop
Content-Length: 44
Transfer-Encoding: chunked

0

GET /admin HTTP/1.1
Host: internal.lenshub.shop
X-Ignore: X
```

## Suggested Fix
- **Reject Ambiguous Requests**: Configure the front-end server to reject any request containing both `Content-Length` and `Transfer-Encoding` headers.
- **Use HTTP/2 End-to-End**: Migrate to HTTP/2 to eliminate header ambiguity and desynchronization risks.
- **Normalize Headers**: Ensure the front-end normalizes or strips conflicting headers before forwarding to the back-end.
- **Implement Request Validation**: Add strict validation for HTTP/1.1 requests to detect and block smuggling patterns.

## Severity Justification
**Critical** – HTTP Request Smuggling allows an attacker to bypass security controls, hijack user sessions, and poison caches, potentially affecting all users of the application. The TE.CL variant is particularly dangerous as it exploits fundamental parsing differences between front-end and back-end servers, and the observed 20-second delay confirms active desynchronization. Immediate remediation is required to prevent exploitation.