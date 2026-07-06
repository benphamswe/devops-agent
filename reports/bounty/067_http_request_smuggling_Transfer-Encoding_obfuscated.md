## Summary
A high-severity HTTP Request Smuggling vulnerability (TE.TE desync) was identified at `https://www.lenshub.shop/trust`. By obfuscating the `Transfer-Encoding` header with an extra space before the colon (`Transfer-Encoding : chunked`), the front-end and back-end servers disagree on which header to process, enabling request smuggling.

## Steps to Reproduce
1. Send a crafted HTTP request to `https://www.lenshub.shop/trust` with an obfuscated `Transfer-Encoding` header.
2. Observe that the front-end server interprets the obfuscated header as invalid and falls back to `Content-Length`, while the back-end processes it as `chunked`.
3. This desynchronization allows an attacker to prepend a malicious request body that will be interpreted as a new request by the back-end.

## Impact
An attacker can:
- Poison the socket connection to hijack subsequent user requests.
- Bypass security controls (e.g., WAF, authentication).
- Perform cache poisoning, session hijacking, or data theft.
- Potentially execute reflected XSS or SSRF depending on application logic.

## Proof of Concept (payload in code block)
```http
POST /trust HTTP/1.1
Host: www.lenshub.shop
Content-Length: 44
Transfer-Encoding : chunked

0

GET /admin HTTP/1.1
Host: internal.lenshub.shop
Foo: bar
```

## Suggested Fix
- Reject any request with multiple or malformed `Transfer-Encoding` headers.
- Normalize header parsing to ignore whitespace variations.
- Migrate to HTTP/2 to eliminate header parsing ambiguities.
- Implement strict request validation at the reverse proxy level.

## Severity Justification
**Severity: High**  
This vulnerability allows an attacker to fully desynchronize the front-end and back-end servers, leading to request hijacking, cache poisoning, and potential access to internal endpoints. The attack requires no authentication and can be executed remotely with a single crafted request.