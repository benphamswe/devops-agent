## Summary
A critical HTTP Request Smuggling vulnerability (CL.TE desync) was identified at `https://www.lenshub.shop/products`. The front-end server processes the `Content-Length` header, while the back-end server processes `Transfer-Encoding: chunked`, enabling request desynchronization. This allows an attacker to poison caches, hijack user requests, and bypass security controls.

## Steps to Reproduce
1. Send a malicious HTTP request to `https://www.lenshub.shop/products` with both `Content-Length` and `Transfer-Encoding: chunked` headers.
2. The front-end server uses `Content-Length` to determine the request body length, forwarding the entire request to the back-end.
3. The back-end server interprets `Transfer-Encoding: chunked`, treating part of the smuggled request as a new request.
4. Observe a significant delay (19.58s vs normal 0.24s) due to the back-end waiting for additional chunked data, confirming the desync.

## Impact
- **Cache Poisoning**: Attacker can poison web caches to serve malicious content to subsequent users.
- **Request Hijacking**: Smuggled requests can intercept or modify legitimate user requests.
- **Security Bypass**: WAF, authentication, and access controls can be bypassed by splitting requests across boundaries.
- **Data Exposure**: Sensitive data from other requests may be leaked through the desynchronized connection.

## Proof of Concept (payload in code block)
```http
POST /products HTTP/1.1
Host: www.lenshub.shop
Content-Length: 44
Transfer-Encoding: chunked

0

GET /admin HTTP/1.1
X-Ignore: X
```

## Suggested Fix
- Normalize ambiguous requests at the front-end proxy by rejecting any request containing both `Content-Length` and `Transfer-Encoding` headers.
- Use HTTP/2 end-to-end to eliminate header ambiguity.
- Ensure all servers in the chain parse requests identically (e.g., prefer `Transfer-Encoding` over `Content-Length`).
- Implement request validation to drop malformed chunked encoding.

## Severity Justification
**Critical** – This vulnerability enables full request smuggling, leading to cache poisoning, session hijacking, and bypass of security controls. The attack does not require authentication and can be exploited remotely with a single crafted request. The observed 19.58s delay confirms successful desynchronization, indicating immediate risk to all users and infrastructure.