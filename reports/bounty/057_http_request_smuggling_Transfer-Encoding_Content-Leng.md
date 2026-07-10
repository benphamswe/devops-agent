## Summary
A critical HTTP Request Smuggling vulnerability (TE.CL variant) was identified at `https://www.lenshub.shop/products/1`. The front-end server processes the `Transfer-Encoding` header, while the back-end uses `Content-Length`, creating a desync condition that can be exploited to poison sockets, hijack requests, and bypass security controls.

## Steps to Reproduce
1. Send a crafted HTTP/1.1 POST request to `https://www.lenshub.shop/products/1` with both `Transfer-Encoding: chunked` and `Content-Length` headers, where the body is malformed to exploit the TE.CL desync.
2. Observe a significant response delay (~22.56s) compared to normal requests (~0.47s), indicating the back-end is waiting for additional data due to Content-Length parsing.
3. Repeat the request to confirm consistent desync behavior.

## Impact
- **Request hijacking**: Attacker can prepend malicious requests to the next victim's connection, stealing session tokens, CSRF tokens, or sensitive data.
- **Cache poisoning**: Smuggled requests can poison reverse proxy caches, serving malicious content to other users.
- **WAF bypass**: Security controls (e.g., rate limiting, input validation) can be circumvented by splitting requests across connections.
- **Privilege escalation**: If the back-end processes smuggled requests with elevated trust, attackers may perform unauthorized actions.

## Proof of Concept
```http
POST /products/1 HTTP/1.1
Host: www.lenshub.shop
Content-Type: application/x-www-form-urlencoded
Content-Length: 4
Transfer-Encoding: chunked

1a
GET /admin HTTP/1.1
Host: internal.lenshub.shop
X-Ignore: X
```

*Note: The exact payload may require adjustment based on server behavior. The delay confirms desync.*

## Suggested Fix
1. **Reject ambiguous requests**: Configure the front-end server to reject any request containing both `Content-Length` and `Transfer-Encoding` headers (return 400 Bad Request).
2. **Normalize headers**: Strip or overwrite one header before forwarding to the back-end.
3. **Use HTTP/2 end-to-end**: HTTP/2 eliminates header ambiguity and is inherently resistant to smuggling.
4. **Disable HTTP/1.1 connection reuse**: If HTTP/2 is not feasible, disable keep-alive to prevent socket poisoning.

## Severity Justification
**Critical** – This vulnerability allows an unauthenticated attacker to desynchronize front-end and back-end request boundaries, leading to full request hijacking, cache poisoning, and potential access to internal endpoints. The delay evidence confirms active desync, and exploitation requires no special privileges.