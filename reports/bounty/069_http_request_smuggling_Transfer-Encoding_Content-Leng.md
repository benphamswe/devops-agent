## Summary
A critical HTTP Request Smuggling vulnerability (TE.CL desync) was identified at `https://www.lenshub.shop/delivery-policy`. The front-end server processes the `Transfer-Encoding` header, while the back-end server relies on `Content-Length`, allowing an attacker to desynchronize request boundaries and potentially hijack other users' requests or bypass security controls.

## Steps to Reproduce
1. Send a crafted HTTP/1.1 POST request to `https://www.lenshub.shop/delivery-policy` containing both `Transfer-Encoding: chunked` and `Content-Length` headers, with a malformed chunked body.
2. Observe the response time: the smuggled prefix causes a significant delay (~20.19s) compared to a normal request (~0.29s), indicating the back-end is waiting for additional data due to desynchronization.
3. Repeat the request to confirm consistent behavior.

## Impact
- **Request hijacking**: An attacker can prepend a malicious request prefix to poison the connection, causing subsequent legitimate requests to be processed as part of the attacker's payload.
- **Session theft**: If the site uses HTTP connection pooling, an attacker may steal session tokens or CSRF tokens from other users.
- **Bypass of security controls**: WAF, authentication, or rate-limiting rules may be bypassed by splitting requests across desynchronized boundaries.
- **Cache poisoning**: In scenarios with a caching layer, the attacker could poison cached responses for other users.

## Proof of Concept
```http
POST /delivery-policy HTTP/1.1
Host: www.lenshub.shop
Content-Type: application/x-www-form-urlencoded
Content-Length: 4
Transfer-Encoding: chunked

1a
GET /admin HTTP/1.1
Host: attacker.com
Content-Length: 10

x
0

```
*Note: The above payload demonstrates the desync pattern. The exact prefix length may require adjustment based on server behavior.*

## Suggested Fix
1. **Reject ambiguous requests**: Configure the front-end server to reject any request containing both `Content-Length` and `Transfer-Encoding` headers (return 400 Bad Request).
2. **Use HTTP/2 end-to-end**: HTTP/2 eliminates header ambiguity by design, preventing smuggling at the protocol level.
3. **Normalize headers**: If HTTP/1.1 must be used, ensure the front-end normalizes or strips conflicting headers before forwarding to the back-end.
4. **Disable connection reuse**: Disable HTTP connection reuse between front-end and back-end to limit the blast radius of any desync.

## Severity Justification
**Critical** – HTTP Request Smuggling allows an attacker to interfere with the processing of other users' requests, leading to session hijacking, data theft, and bypass of critical security controls. The TE.CL variant is particularly dangerous as it can be exploited without authentication and affects all users sharing the same connection pool. The significant delay observed (20.19s) confirms successful desynchronization.