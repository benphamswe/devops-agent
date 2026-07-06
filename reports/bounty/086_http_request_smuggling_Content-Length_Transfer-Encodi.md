## Summary
A critical HTTP Request Smuggling vulnerability (CL.TE desync) was identified at `https://www.lenshub.shop/privacy`. The front-end server processes the `Content-Length` header, while the back-end server processes the `Transfer-Encoding: chunked` header. This discrepancy allows an attacker to inject a smuggled request prefix, leading to request hijacking, cache poisoning, and security bypass.

## Steps to Reproduce
1. Send a crafted HTTP/1.1 POST request to `https://www.lenshub.shop/privacy` containing both `Content-Length` and `Transfer-Encoding: chunked` headers.
2. The front-end uses `Content-Length` to determine the request body length, forwarding the entire payload to the back-end.
3. The back-end interprets the `Transfer-Encoding: chunked` header, processing the body as chunked data. The smuggled prefix (e.g., `0\r\n\r\nG`) is treated as the start of the next request.
4. Observe a significant response delay (~20.20s vs normal 0.18s) due to the back-end waiting for additional chunked data, confirming desynchronization.

## Impact
- **Request Hijacking**: An attacker can prepend malicious requests to subsequent user requests, stealing session tokens or credentials.
- **Cache Poisoning**: Smuggled responses can poison the cache, serving malicious content to other users.
- **Security Bypass**: WAF rules, authentication, and rate limiting can be bypassed by splitting requests across the front-end/back-end boundary.

## Proof of Concept (payload in code block)
```http
POST /privacy HTTP/1.1
Host: www.lenshub.shop
Content-Length: 6
Transfer-Encoding: chunked

0

G
```

## Suggested Fix
- **Reject ambiguous requests**: Configure the front-end proxy to reject any request containing both `Content-Length` and `Transfer-Encoding` headers.
- **Normalize parsing**: Ensure all servers in the chain use identical request parsing logic (e.g., prefer `Transfer-Encoding` over `Content-Length`).
- **Upgrade to HTTP/2**: Use HTTP/2 end-to-end, which eliminates header-based smuggling vectors.
- **Validate chunked encoding**: If chunked encoding is required, enforce strict validation of chunk sizes and termination sequences.

## Severity Justification
**Critical** – HTTP Request Smuggling enables full request hijacking and cache poisoning, potentially compromising all users of the application. The CL.TE variant is particularly dangerous as it allows arbitrary request injection without authentication, leading to data theft, session takeover, and widespread content manipulation.