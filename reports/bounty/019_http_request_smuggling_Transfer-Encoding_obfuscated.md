## Summary
A high-severity HTTP Request Smuggling vulnerability (TE.TE desync) was identified at `https://www.lenshub.shop/products`. By obfuscating the `Transfer-Encoding` header with a trailing space (`Transfer-Encoding : chunked`), the front-end and back-end servers disagree on which header to process, enabling request smuggling. This can lead to cache poisoning, session hijacking, or bypassing security controls.

## Steps to Reproduce
1. Send a crafted HTTP/1.1 request to `https://www.lenshub.shop/products` with an obfuscated `Transfer-Encoding` header:
   - `Transfer-Encoding : chunked` (space before colon)
2. Include a smuggled prefix request body (e.g., `GPOST /admin HTTP/1.1`) after the chunked content.
3. Observe that the front-end server processes the legitimate `Content-Length` header, while the back-end interprets the obfuscated `Transfer-Encoding`, causing desynchronization.
4. Confirm via timing differences or by observing the smuggled request being processed by the back-end.

## Impact
- **Cache Poisoning**: Smuggle malicious responses into cached content, affecting other users.
- **Session Hijacking**: Steal or manipulate session tokens by injecting requests.
- **Security Bypass**: Circumvent WAF rules, authentication, or access controls.
- **Data Exposure**: Access internal endpoints or sensitive data.

## Proof of Concept (payload in code block)
```http
POST /products HTTP/1.1
Host: www.lenshub.shop
Content-Length: 44
Transfer-Encoding : chunked

0

GPOST /admin HTTP/1.1
Host: internal
Content-Length: 15

x
```
*Note: Adjust `Content-Length` values based on actual server behavior.*

## Suggested Fix
- Reject requests with multiple or malformed `Transfer-Encoding` headers (e.g., extra spaces, tabs).
- Normalize header parsing to ignore obfuscation (e.g., strip whitespace before colon).
- Migrate to HTTP/2 to eliminate header parsing ambiguities.
- Validate that front-end and back-end servers agree on request boundaries.

## Severity Justification
**High** – HTTP Request Smuggling enables critical attacks (cache poisoning, session hijacking, WAF bypass) with low complexity. The obfuscation technique is well-documented and easily exploitable, posing a direct risk to user data and infrastructure integrity.