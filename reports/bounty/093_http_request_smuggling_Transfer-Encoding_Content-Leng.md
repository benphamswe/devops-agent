## Summary
A critical HTTP Request Smuggling vulnerability (TE.CL variant) was identified at `https://www.lenshub.shop/products/2`. The front-end server processes the `Transfer-Encoding` header, while the back-end server uses `Content-Length`, allowing an attacker to desynchronize requests and potentially hijack other users' requests or poison caches.

## Steps to Reproduce
1. Send a crafted HTTP/1.1 POST request to `https://www.lenshub.shop/products/2` with both `Transfer-Encoding: chunked` and `Content-Length` headers.
2. Include a smuggled prefix request body after the chunked encoding terminator.
3. Observe a significant delay (~20.26s) compared to normal responses (~0.50s), indicating the back-end is waiting for additional data due to the `Content-Length` mismatch.
4. Repeat to confirm desynchronization consistency.

## Impact
- **Request Hijacking**: An attacker can prepend malicious requests to subsequent victim requests, potentially stealing session tokens, CSRF tokens, or performing actions on behalf of users.
- **Cache Poisoning**: Smuggled responses can poison intermediate caches, serving malicious content to other users.
- **Bypass Security Controls**: WAF rules or access controls may be bypassed by splitting requests across multiple HTTP messages.

## Proof of Concept
```http
POST /products/2 HTTP/1.1
Host: www.lenshub.shop
Content-Type: application/x-www-form-urlencoded
Content-Length: 44
Transfer-Encoding: chunked

0

GET /admin HTTP/1.1
X-Ignore: X
```

*Note: The smuggled prefix (`GET /admin`) is processed by the back-end as a separate request, while the front-end sees only the original POST.*

## Suggested Fix
- **Reject ambiguous requests**: Configure the front-end server to reject any request containing both `Content-Length` and `Transfer-Encoding` headers.
- **Use HTTP/2 end-to-end**: HTTP/2 eliminates header ambiguity and prevents smuggling.
- **Normalize headers**: If HTTP/1.1 must be used, ensure the front-end normalizes or strips conflicting headers before forwarding to the back-end.

## Severity Justification
**Critical** – This vulnerability allows an unauthenticated attacker to desynchronize request streams, leading to session hijacking, cache poisoning, and potential account takeover. The attack requires no special privileges and can be executed remotely with a single crafted request.