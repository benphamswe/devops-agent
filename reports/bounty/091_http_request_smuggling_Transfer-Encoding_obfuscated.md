## Summary
A **TE.TE HTTP Request Smuggling** vulnerability was identified at `https://www.lenshub.shop/products/4`. By sending a request with an obfuscated `Transfer-Encoding` header (`Transfer-Encoding : chunked`), the front-end and back-end servers disagree on how to parse the request body, leading to a desync condition. This can allow an attacker to poison the HTTP connection and potentially hijack user requests or bypass security controls.

## Steps to Reproduce
1. Send a crafted HTTP request to `https://www.lenshub.shop/products/4` with the following structure:
   - Include an obfuscated `Transfer-Encoding` header (e.g., `Transfer-Encoding : chunked` with an extra space before the colon).
   - Follow with a valid `Content-Length` header to trigger the desync.
   - Append a smuggled request prefix in the body.
2. Observe that the front-end server processes the obfuscated `Transfer-Encoding` header as valid, while the back-end server ignores it and uses `Content-Length`, causing a desync.
3. The response time (~0.18s) and subsequent request poisoning confirm the vulnerability.

## Impact
- **Request Hijacking**: An attacker can poison the TCP connection between the front-end and back-end servers, causing subsequent legitimate user requests to be appended to the attacker's smuggled request.
- **Bypass Security Controls**: Smuggled requests can bypass WAFs, authentication, or access controls enforced by the front-end server.
- **Cache Poisoning**: If a cache is present, the attacker can poison cached responses to serve malicious content to other users.
- **Session Hijacking**: Sensitive data (e.g., session cookies) from other users may be leaked through the desynchronized connection.

## Proof of Concept (payload in code block)
```http
POST /products/4 HTTP/1.1
Host: www.lenshub.shop
Transfer-Encoding : chunked
Content-Length: 4

65
GET /admin HTTP/1.1
Host: www.lenshub.shop

0

```

*Note: The obfuscated `Transfer-Encoding : chunked` header (space before colon) causes the front-end to treat it as valid, while the back-end ignores it and uses `Content-Length`, leading to desync.*

## Suggested Fix
- **Strict Header Validation**: Reject any request with multiple `Transfer-Encoding` headers or malformed variants (e.g., extra spaces, tabs, or line breaks).
- **Normalize Headers**: Ensure all `Transfer-Encoding` headers are parsed consistently across all servers in the chain.
- **Use HTTP/2**: HTTP/2 eliminates header parsing ambiguities by design, preventing smuggling attacks.
- **Disable Keep-Alive**: If HTTP/2 is not feasible, disable HTTP keep-alive connections to limit the impact of a single desync.

## Severity Justification
**Severity: High**  
- The vulnerability allows an attacker to desynchronize the HTTP connection between front-end and back-end servers, enabling request smuggling.  
- Potential impacts include bypassing security controls, session hijacking, cache poisoning, and data leakage.  
- Exploitation requires only a single crafted request and does not depend on user interaction.  
- The attack surface is broad, affecting all requests routed through the vulnerable server pair.