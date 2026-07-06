## Summary
A TE.TE HTTP Request Smuggling vulnerability was identified at `https://www.lenshub.shop/cookies`. By sending a request with an obfuscated `Transfer-Encoding` header (`Transfer-Encoding : chunked`), the front-end and back-end servers disagree on which header to process, enabling request desynchronization. This can lead to cache poisoning, session hijacking, or bypassing security controls.

## Steps to Reproduce
1. Send a crafted HTTP request to `https://www.lenshub.shop/cookies` with an obfuscated `Transfer-Encoding` header.
2. Observe that the server processes the request as chunked, while a second `Transfer-Encoding` header (or lack thereof) is ignored by one server.
3. Inject a malicious prefix request body to poison the next connection’s request.

## Impact
- **Cache poisoning**: Attacker can poison web caches to serve malicious content to other users.
- **Session hijacking**: Smuggled requests can steal or manipulate session tokens.
- **Security control bypass**: WAF, rate limiting, or authentication checks can be bypassed by splitting requests across connections.

## Proof of Concept (payload in code block)
```http
POST /cookies HTTP/1.1
Host: www.lenshub.shop
Content-Type: application/x-www-form-urlencoded
Content-Length: 4
Transfer-Encoding : chunked

65
POST /admin HTTP/1.1
Host: www.lenshub.shop
Content-Length: 15

x=1
0

```
*Note: The obfuscated `Transfer-Encoding` header (space before colon) causes parsing discrepancies.*

## Suggested Fix
- Reject any request with multiple or malformed `Transfer-Encoding` headers.
- Normalize header parsing across front-end and back-end servers (e.g., strip whitespace, reject obfuscated values).
- Migrate to HTTP/2 to eliminate header parsing ambiguities.

## Severity Justification
**High** – HTTP Request Smuggling can lead to severe consequences including cache poisoning, session hijacking, and bypassing security controls. The attack is remotely exploitable without authentication and can affect multiple users.