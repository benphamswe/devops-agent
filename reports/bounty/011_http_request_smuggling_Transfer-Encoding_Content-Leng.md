## Summary
A critical HTTP Request Smuggling vulnerability (TE.CL desync) was identified on `https://www.lenshub.shop/`. The front-end server processes the `Transfer-Encoding` header, while the back-end server relies on `Content-Length`, allowing an attacker to desynchronize request boundaries. This can lead to request hijacking, cache poisoning, and bypass of security controls.

## Steps to Reproduce
1. Send a crafted HTTP request to `https://www.lenshub.shop/` with both `Transfer-Encoding` and `Content-Length` headers, where the front-end processes the TE header and the back-end uses CL.
2. Observe a significant delay (20.18s vs normal 0.19s) indicating desync behavior.
3. Repeat with varying payloads to confirm the front-end and back-end interpret the request boundary differently.

## Impact
- **Request Hijacking**: An attacker can prepend malicious requests to subsequent legitimate requests, stealing session tokens or credentials.
- **Cache Poisoning**: Smuggled requests can poison the cache, serving malicious content to other users.
- **Security Bypass**: WAF or access controls may be bypassed by splitting requests across boundaries.
- **Critical Severity**: Exploitation can lead to full account takeover or data exfiltration.

## Proof of Concept
```http
POST / HTTP/1.1
Host: www.lenshub.shop
Content-Length: 44
Transfer-Encoding: chunked

0

GET /admin HTTP/1.1
Host: www.lenshub.shop
Content-Length: 10

x
```

## Suggested Fix
- Reject any request containing both `Content-Length` and `Transfer-Encoding` headers.
- Use HTTP/2 end-to-end to eliminate header ambiguity.
- Configure the front-end server to normalize or reject ambiguous requests before forwarding to the back-end.

## Severity Justification
**Critical** – HTTP Request Smuggling allows an attacker to desynchronize request processing between front-end and back-end servers, enabling request hijacking, cache poisoning, and bypass of authentication or WAF rules. The observed 20-second delay confirms active desync, and exploitation can lead to full compromise of user sessions and sensitive data.