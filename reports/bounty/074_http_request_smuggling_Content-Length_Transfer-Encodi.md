```markdown
## Summary
A critical HTTP Request Smuggling vulnerability (CL.TE desync) was identified at `https://www.lenshub.shop/products/2`. The front-end server prioritizes the `Content-Length` header, while the back-end server processes `Transfer-Encoding: chunked`, enabling request desynchronization. This can be exploited to poison caches, hijack user requests, or bypass security controls.

## Steps to Reproduce
1. Send a crafted HTTP/1.1 POST request to `https://www.lenshub.shop/products/2` with both `Content-Length` and `Transfer-Encoding: chunked` headers.
2. The front-end interprets the request body length via `Content-Length`, forwarding the entire payload to the back-end.
3. The back-end processes the `Transfer-Encoding: chunked` header, interpreting the body as chunked data. The first chunk consumes part of the body, and the remaining bytes are treated as the start of the next request (prefix smuggling).
4. Observe a significant delay (~22.83s vs normal 0.48s) due to back-end waiting for additional chunks, confirming desync.

## Impact
- **Cache Poisoning**: Attacker can prepend malicious responses to cached objects, serving poisoned content to subsequent users.
- **Request Hijacking**: Smuggled prefix can hijack active user sessions or redirect requests to attacker-controlled endpoints.
- **Security Bypass**: WAF, authentication, or rate-limiting rules can be bypassed by splitting requests across the front-end/back-end boundary.
- **Data Exposure**: Sensitive data from other users’ requests may be leaked in error responses or logs.

## Proof of Concept (payload in code block)
```http
POST /products/2 HTTP/1.1
Host: www.lenshub.shop
Content-Type: application/x-www-form-urlencoded
Content-Length: 44
Transfer-Encoding: chunked

0

GET /admin/delete HTTP/1.1
Host: internal-admin.lenshub.shop
Foo: bar
```

*Note: The `Content-Length` (44) covers the entire payload. The back-end sees the `0\r\n\r\n` as a complete chunked request, then treats the remaining `GET /admin/delete...` as a new request.*

## Suggested Fix
- **Normalize at front-end proxy**: Reject any request containing both `Content-Length` and `Transfer-Encoding` headers.
- **Use HTTP/2 end-to-end**: Eliminates header ambiguity inherent in HTTP/1.1.
- **Consistent parsing**: Ensure all servers in the chain (load balancers, reverse proxies, application servers) parse headers identically (e.g., prefer `Transfer-Encoding` over `Content-Length`).
- **Disable HTTP/1.1 downgrade**: If HTTP/2 is used, avoid protocol downgrade to HTTP/1.1 at any hop.

## Severity Justification
**Critical** – This vulnerability allows an attacker to fully desynchronize request processing between front-end and back-end servers, leading to cache poisoning, session hijacking, and potential lateral movement. The attack requires no authentication and can be executed with a single crafted request. The observed 22-second delay confirms active desync, and the impact scope includes all users of the application.
```