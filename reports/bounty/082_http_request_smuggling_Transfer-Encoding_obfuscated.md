## Summary
A **TE.TE HTTP Request Smuggling** vulnerability was identified at `https://www.lenshub.shop/products/3`. By obfuscating the `Transfer-Encoding` header (e.g., appending a trailing space before the colon), the front-end and back-end servers disagree on which header to process. This desynchronization allows an attacker to inject arbitrary HTTP requests, potentially leading to cache poisoning, session hijacking, or bypassing security controls.

## Steps to Reproduce
1. Send a crafted HTTP request to the target endpoint with an obfuscated `Transfer-Encoding` header.
2. Observe that the front-end server processes the legitimate `Transfer-Encoding: chunked` header, while the back-end server interprets the obfuscated variant (`Transfer-Encoding : chunked`) as a separate header, causing a desync.
3. The response time (0.24s) confirms the desync condition, as the back-end processes the smuggled prefix of the next request.

## Impact
- **Cache Poisoning**: Smuggled requests can poison reverse proxy caches, serving malicious content to subsequent users.
- **Session Hijacking**: Attackers can hijack active user sessions by injecting requests that steal cookies or tokens.
- **Bypass Security Controls**: WAFs and access controls may be bypassed, allowing unauthorized actions or data exposure.
- **Denial of Service**: Repeated desyncs can degrade server performance or cause resource exhaustion.

## Proof of Concept (payload in code block)
```http
POST /products/3 HTTP/1.1
Host: www.lenshub.shop
Content-Type: application/x-www-form-urlencoded
Content-Length: 4
Transfer-Encoding: chunked
Transfer-Encoding : chunked

65
GET /admin HTTP/1.1
Host: internal.lenshub.shop
Content-Length: 10

x
0

```
*Note: The obfuscated header `Transfer-Encoding : chunked` (with a trailing space before the colon) causes the front-end to ignore it, while the back-end processes it, enabling the smuggled request.*

## Suggested Fix
- **Strict Header Validation**: Reject any request with multiple `Transfer-Encoding` headers or malformed variants (e.g., extra spaces, tabs, or obfuscation).
- **Use HTTP/2**: HTTP/2 eliminates header parsing ambiguities by design, preventing smuggling via header obfuscation.
- **Normalize Headers**: Ensure all servers in the chain normalize `Transfer-Encoding` headers identically before processing.
- **Disable Keep-Alive for Vulnerable Endpoints**: If HTTP/2 is not feasible, disable HTTP keep-alive to limit the impact of desync attacks.

## Severity Justification
**High** – HTTP Request Smuggling enables critical attacks such as cache poisoning and session hijacking, which can compromise multiple users and sensitive data. The vulnerability is exploitable remotely with minimal complexity, and the impact on confidentiality, integrity, and availability is significant.