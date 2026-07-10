## Summary
A TE.TE HTTP Request Smuggling vulnerability was identified at `https://www.lenshub.shop/products/4`. By sending an obfuscated `Transfer-Encoding` header (`Transfer-Encoding : chunked`), the front-end and back-end servers disagree on which header to process, allowing request desynchronization. This can lead to request smuggling, cache poisoning, and session hijacking.

## Steps to Reproduce
1. Send a crafted HTTP request to `https://www.lenshub.shop/products/4` with an obfuscated `Transfer-Encoding` header.
2. Observe the server response time and behavior indicating a desync condition.
3. Confirm the desync by sending a follow-up request that is processed as part of the smuggled request body.

## Impact
- **Request smuggling**: Attackers can bypass security controls, poison web caches, or hijack user sessions.
- **Cache poisoning**: Malicious responses can be cached and served to other users.
- **Session hijacking**: Sensitive data from other users' requests may be intercepted.

## Proof of Concept (payload in code block)
```http
POST /products/4 HTTP/1.1
Host: www.lenshub.shop
Content-Length: 4
Transfer-Encoding: chunked
Transfer-Encoding : chunked

1a
GET /admin HTTP/1.1
Host: internal
Foo: bar
0

```
*Note: The obfuscated header `Transfer-Encoding : chunked` (with a space before the colon) causes the front-end to ignore it, while the back-end processes it, leading to desync.*

## Suggested Fix
- Strictly validate `Transfer-Encoding` headers; reject requests with multiple or malformed values.
- Normalize header parsing across all servers in the chain.
- Migrate to HTTP/2 to eliminate header parsing ambiguities.

## Severity Justification
**High** – This vulnerability enables request smuggling, which can lead to cache poisoning, session hijacking, and bypassing of security controls. The attack requires no authentication and can be executed remotely with minimal complexity.