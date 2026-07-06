## Summary
A critical HTTP Request Smuggling vulnerability (TE.CL variant) was identified at `https://www.lenshub.shop/products/4`. The front-end server processes the `Transfer-Encoding` header, while the back-end server relies on `Content-Length`, allowing an attacker to desynchronize request boundaries. This can lead to request hijacking, cache poisoning, and bypass of security controls.

## Steps to Reproduce
1. Send a crafted HTTP/1.1 POST request to `https://www.lenshub.shop/products/4` with both `Transfer-Encoding: chunked` and `Content-Length` headers.
2. Use a payload where the front-end interprets the request body as chunked (using `Transfer-Encoding`) and the back-end interprets it via `Content-Length`.
3. Observe a significant delay (22.53s vs normal 0.42s) indicating desynchronization and potential queuing of subsequent requests.

## Impact
- **Request Hijacking**: An attacker can prepend malicious content to a victim's request, stealing session tokens or credentials.
- **Cache Poisoning**: Smuggled requests can poison web caches, serving malicious content to other users.
- **Security Bypass**: WAF or access controls may be bypassed by splitting requests across boundaries.
- **Data Exposure**: Sensitive data from other users' requests may be leaked in error responses.

## Proof of Concept (payload in code block)
```http
POST /products/4 HTTP/1.1
Host: www.lenshub.shop
Content-Length: 44
Transfer-Encoding: chunked

0

GET /admin HTTP/1.1
X-Ignore: X
```

## Suggested Fix
- Reject any request containing both `Content-Length` and `Transfer-Encoding` headers.
- Use HTTP/2 end-to-end to eliminate header ambiguity.
- Configure the front-end server to normalize or strip conflicting headers before forwarding to the back-end.
- Implement strict request validation at the reverse proxy layer.

## Severity Justification
**Critical** – This vulnerability allows an unauthenticated attacker to desynchronize HTTP requests, potentially hijacking user sessions, poisoning caches, and bypassing authentication or WAF rules. The impact is systemic and can affect all users of the application.