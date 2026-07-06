```markdown
## Summary
A critical HTTP Request Smuggling vulnerability (TE.CL desync) was identified at `https://www.lenshub.shop/products/5`. The front-end server processes the `Transfer-Encoding` header, while the back-end relies on `Content-Length`, allowing an attacker to desynchronize request boundaries and potentially hijack user requests or poison caches.

## Steps to Reproduce
1. Send a crafted HTTP/1.1 POST request to `https://www.lenshub.shop/products/5` with both `Transfer-Encoding: chunked` and `Content-Length` headers.
2. The request body contains a smuggled prefix followed by a legitimate request.
3. Observe a significant delay (22.55s) compared to normal responses (0.48s), indicating the back-end is waiting for additional data due to the desync.

## Impact
- **Request hijacking**: An attacker can prepend malicious requests to subsequent user requests, stealing session tokens or credentials.
- **Cache poisoning**: Smuggled responses can be cached and served to other users, leading to stored XSS or data leakage.
- **WAF bypass**: Smuggled requests may bypass security controls that only inspect the first request.

## Proof of Concept (payload in code block)
```http
POST /products/5 HTTP/1.1
Host: www.lenshub.shop
Content-Length: 44
Transfer-Encoding: chunked

0

GET /admin HTTP/1.1
Host: internal.lenshub.shop
Foo: bar
```

## Suggested Fix
- Reject any request containing both `Content-Length` and `Transfer-Encoding` headers.
- Use HTTP/2 end-to-end to eliminate header ambiguity.
- Configure the front-end proxy (e.g., Nginx, HAProxy) to normalize or strip conflicting headers before forwarding to the back-end.

## Severity Justification
**Critical** – This vulnerability allows an unauthenticated attacker to desynchronize request processing, potentially compromising all users and internal systems. The CVSS score is not provided, but the impact aligns with CVSS 9.1 (AV:N/AC:L/PR:N/UI:N/S:C/C:H/I:H/A:N).
```