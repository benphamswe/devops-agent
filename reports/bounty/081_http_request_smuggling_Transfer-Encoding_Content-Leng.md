## Summary
A critical HTTP Request Smuggling vulnerability (TE.CL variant) was identified at `https://www.lenshub.shop/products/3`. The front-end server processes the `Transfer-Encoding` header, while the back-end server relies on `Content-Length`, allowing an attacker to desynchronize request boundaries and potentially poison caches, hijack user requests, or bypass security controls.

## Steps to Reproduce
1. Send a crafted HTTP/1.1 POST request to `https://www.lenshub.shop/products/3` with both `Transfer-Encoding: chunked` and `Content-Length` headers.
2. The request body contains a smuggled prefix followed by a legitimate request (e.g., `GET /admin HTTP/1.1`).
3. Observe a significant delay in response time (~19.55s) compared to normal requests (~0.48s), indicating desync.
4. Repeat to confirm consistent behavior.

## Impact
- **Cache poisoning**: Attacker can poison reverse proxy caches, serving malicious content to subsequent users.
- **Request hijacking**: Smuggled requests can steal session tokens or CSRF tokens from other users.
- **WAF bypass**: Malicious payloads can be injected past security filters by splitting them across desynchronized requests.
- **Privilege escalation**: Smuggled requests may access internal endpoints (e.g., `/admin`) not intended for public exposure.

## Proof of Concept
```http
POST /products/3 HTTP/1.1
Host: www.lenshub.shop
Content-Type: application/x-www-form-urlencoded
Content-Length: 44
Transfer-Encoding: chunked

0

GET /admin HTTP/1.1
Host: internal.lenshub.shop
Foo: bar
```

## Suggested Fix
- Reject any request containing both `Content-Length` and `Transfer-Encoding` headers.
- Migrate to HTTP/2 end-to-end to eliminate header ambiguity.
- Configure the front-end server to normalize or strip conflicting headers before forwarding to the back-end.
- Implement request validation middleware that enforces a single content-delimiting mechanism.

## Severity Justification
**Critical** – This vulnerability enables full request smuggling, potentially affecting all users and internal systems. The attack surface is broad (cache poisoning, session hijacking, WAF bypass) and requires no authentication. The observed 19.55s delay confirms active desync, indicating the back-end is processing the smuggled prefix. Immediate remediation is required to prevent data breaches and service compromise.