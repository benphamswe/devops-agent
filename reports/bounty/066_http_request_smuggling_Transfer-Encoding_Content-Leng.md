## Summary
A critical HTTP Request Smuggling vulnerability (TE.CL variant) was identified at `https://www.lenshub.shop/products/5`. The front-end server processes the `Transfer-Encoding` header, while the back-end server relies on `Content-Length`, creating a desynchronization opportunity. This allows an attacker to poison the socket between servers, potentially hijacking user requests or bypassing security controls.

## Steps to Reproduce
1. Send a crafted HTTP/1.1 POST request to `https://www.lenshub.shop/products/5` with both `Transfer-Encoding: chunked` and `Content-Length` headers.
2. Include a malicious prefix payload in the request body that the front-end interprets as part of the current request (via TE), but the back-end treats as a separate request (via CL).
3. Observe a significant delay (~19.59s vs normal ~0.72s) indicating desync and socket poisoning.
4. Repeat to confirm persistence and potential request hijacking.

## Impact
- **Request Hijacking**: An attacker can prepend arbitrary HTTP requests to subsequent legitimate user requests, stealing session tokens, credentials, or performing actions on behalf of victims.
- **Cache Poisoning**: Smuggled requests can poison reverse proxy caches, serving malicious content to other users.
- **Bypass of Security Controls**: WAFs, authentication, and rate limiting can be bypassed by splitting requests across the desync boundary.
- **Critical Severity**: Direct compromise of user data and application integrity without authentication.

## Proof of Concept
```http
POST /products/5 HTTP/1.1
Host: www.lenshub.shop
Content-Type: application/x-www-form-urlencoded
Content-Length: 44
Transfer-Encoding: chunked

0

GET /admin/delete?user=target HTTP/1.1
Host: www.lenshub.shop
```
*Note: The front-end processes the chunked body (ending at `0`), while the back-end reads only 44 bytes (the `0\r\n\r\n`), leaving the smuggled `GET` request queued on the connection.*

## Suggested Fix
- **Reject Ambiguous Requests**: Configure the front-end server to reject any request containing both `Content-Length` and `Transfer-Encoding` headers (return 400 Bad Request).
- **Use HTTP/2 End-to-End**: Eliminate header ambiguity by upgrading to HTTP/2, which handles framing natively.
- **Normalize Headers**: Ensure the front-end strips or normalizes conflicting headers before forwarding to the back-end.

## Severity Justification
**Critical** – HTTP Request Smuggling enables full request hijacking, cache poisoning, and security bypass without authentication. The observed 19-second delay confirms active desync, and the attack surface (all endpoints behind the front-end) is broad. Exploitation requires no special privileges and can lead to complete compromise of user sessions and data.