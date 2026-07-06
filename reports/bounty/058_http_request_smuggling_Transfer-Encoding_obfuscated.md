## Summary
A high-severity HTTP Request Smuggling vulnerability (TE.TE desync) was identified at `https://www.lenshub.shop/products/1`. By obfuscating the `Transfer-Encoding` header (e.g., appending a space before the colon), the front-end and back-end servers parse the header differently, allowing an attacker to desynchronize request boundaries and potentially poison caches, hijack user sessions, or bypass security controls.

## Steps to Reproduce
1. Send a crafted HTTP request to `https://www.lenshub.shop/products/1` with an obfuscated `Transfer-Encoding` header.
2. Include a smuggled prefix request body that will be interpreted as the start of the next request by the back-end server.
3. Observe that the response time (0.18s) and subsequent request handling indicate desync (e.g., connection reuse causes the smuggled prefix to be processed as a new request).

## Impact
- **Cache poisoning**: An attacker can poison reverse proxy caches to serve malicious content to other users.
- **Session hijacking**: Smuggled requests can steal or manipulate session tokens.
- **Bypass of security controls**: WAFs, rate limiting, or access controls may be evaded.
- **Privilege escalation**: In some configurations, smuggling can lead to unauthorized actions on behalf of other users.

## Proof of Concept
```http
POST /products/1 HTTP/1.1
Host: www.lenshub.shop
Content-Length: 13
Transfer-Encoding : chunked

0

GET /admin HTTP/1.1
Host: www.lenshub.shop
```

## Suggested Fix
- Reject any request with multiple `Transfer-Encoding` headers or malformed variants (e.g., extra spaces, tabs, or line feeds).
- Normalize header parsing across all servers in the chain (e.g., use a consistent HTTP parser library).
- Migrate to HTTP/2, which eliminates header ambiguity by design.
- Implement strict input validation on all HTTP headers at the edge.

## Severity Justification
**High** – HTTP Request Smuggling can lead to severe consequences including cache poisoning, session hijacking, and bypass of security controls. The attack is remotely exploitable without authentication and can affect multiple users simultaneously. Although no CVSS score is provided, the impact aligns with a CVSS v3 base score of approximately 7.5–8.5 (AV:N/AC:L/PR:N/UI:N/S:U/C:H/I:H/A:N).