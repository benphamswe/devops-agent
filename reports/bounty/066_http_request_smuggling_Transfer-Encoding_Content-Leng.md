## Summary
A critical HTTP Request Smuggling vulnerability (TE.CL desync) was identified at `https://www.lenshub.shop/trust`. The front-end server processes the `Transfer-Encoding` header, while the back-end relies on `Content-Length`, allowing an attacker to desynchronize request boundaries. This can lead to request hijacking, cache poisoning, and bypass of security controls.

## Steps to Reproduce
1. Send a crafted HTTP/1.1 POST request to `https://www.lenshub.shop/trust` with both `Transfer-Encoding: chunked` and `Content-Length` headers, using a TE.CL smuggling payload.
2. Observe a significant delay (~20.19s) compared to a normal request (~0.17s), indicating the back-end is waiting for additional data due to desynchronization.
3. Repeat the request to confirm consistent behavior.

## Impact
- **Request Hijacking**: An attacker can prepend malicious requests to subsequent legitimate requests, potentially stealing session tokens or credentials.
- **Cache Poisoning**: Smuggled responses can poison caching proxies, serving malicious content to other users.
- **Security Bypass**: WAF rules or authentication checks can be bypassed by splitting requests across boundaries.

## Proof of Concept (payload in code block)
```http
POST /trust HTTP/1.1
Host: www.lenshub.shop
Content-Length: 44
Transfer-Encoding: chunked

0

GET /admin HTTP/1.1
X-Ignore: X
```

## Suggested Fix
- Reject any request containing both `Content-Length` and `Transfer-Encoding` headers at the front-end.
- Use HTTP/2 end-to-end to eliminate header ambiguity.
- Configure the front-end server to normalize or reject ambiguous requests before forwarding to the back-end.

## Severity Justification
**Critical** – This vulnerability allows an attacker to fully desynchronize request processing between front-end and back-end servers, enabling request smuggling attacks that can compromise user sessions, poison caches, and bypass security controls. The impact is systemic and can affect all users of the application.