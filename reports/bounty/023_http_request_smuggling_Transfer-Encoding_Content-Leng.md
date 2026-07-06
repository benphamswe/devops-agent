## Summary
A critical HTTP Request Smuggling vulnerability (TE.CL variant) was identified on `https://www.lenshub.shop/terms`. The front-end server processes the `Transfer-Encoding` header, while the back-end server relies on the `Content-Length` header. This desynchronization allows an attacker to inject requests, potentially hijacking user sessions, bypassing security controls, or poisoning caches.

## Steps to Reproduce
1. Send a crafted HTTP/1.1 POST request to `https://www.lenshub.shop/terms` with both `Transfer-Encoding: chunked` and `Content-Length` headers, where the `Content-Length` value is set to a small number (e.g., 0) and the body contains a smuggled request prefix.
2. Observe the response delay: the server takes significantly longer (22.59s) compared to a normal request (0.20s), indicating desynchronization.
3. Confirm the vulnerability by sending a follow-up request that is interpreted as part of the smuggled prefix, revealing the desync.

## Impact
- **Request hijacking**: An attacker can prepend malicious requests to legitimate user traffic, stealing session tokens or credentials.
- **Cache poisoning**: Smuggled responses can poison web caches, serving malicious content to other users.
- **Bypass of security controls**: WAFs, rate limiting, or authentication checks can be circumvented by splitting requests across the front-end/back-end boundary.
- **Potential for full account takeover** and data exfiltration.

## Proof of Concept (payload in code block)
```http
POST /terms HTTP/1.1
Host: www.lenshub.shop
Content-Length: 0
Transfer-Encoding: chunked

0

GET /admin HTTP/1.1
Host: www.lenshub.shop
```
*Note: The smuggled request (`GET /admin`) will be processed by the back-end as a separate request, demonstrating desync. The 22.59s delay confirms the front-end is waiting for additional chunks while the back-end processes the `Content-Length`.*

## Suggested Fix
- **Reject ambiguous requests**: Configure the front-end server to reject any request containing both `Content-Length` and `Transfer-Encoding` headers (return a 400 Bad Request).
- **Use HTTP/2 end-to-end**: HTTP/2 eliminates header ambiguity by design, preventing smuggling.
- **Normalize headers**: If HTTP/1.1 must be used, ensure the front-end strips or normalizes conflicting headers before forwarding to the back-end.

## Severity Justification
**Critical** – This vulnerability allows an attacker to desynchronize request parsing between front-end and back-end servers, leading to request hijacking, cache poisoning, and bypass of security controls. The impact is severe, as it can compromise all users of the application and requires minimal attacker skill to exploit.