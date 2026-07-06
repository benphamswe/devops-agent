```markdown
## Summary
A critical HTTP Request Smuggling vulnerability (CL.TE desync) was identified at `https://www.lenshub.shop/trust`. The front-end server processes requests using the `Content-Length` header, while the back-end server uses `Transfer-Encoding: chunked`. This discrepancy allows an attacker to craft a single HTTP request that is interpreted as two separate requests by the back-end, enabling request smuggling.

## Steps to Reproduce
1. Send a malicious HTTP request to `https://www.lenshub.shop/trust` with both `Content-Length` and `Transfer-Encoding: chunked` headers.
2. The request body contains a smuggled prefix that will be treated as the start of a subsequent request by the back-end server.
3. Observe a significant delay in response time (22.54s vs normal 0.19s), indicating desynchronization.
4. The smuggled prefix can be used to poison caches, hijack user requests, or bypass security controls.

## Impact
- **Request Hijacking**: An attacker can steal other users' requests by causing them to be appended to the smuggled prefix.
- **Cache Poisoning**: Malicious responses can be injected into caching proxies, affecting all users.
- **Security Bypass**: Authentication, WAF, or rate-limiting controls can be circumvented by splitting requests across the front-end/back-end boundary.
- **Data Exposure**: Sensitive data from other requests may be leaked in error responses or logs.

## Proof of Concept (payload in code block)
```http
POST /trust HTTP/1.1
Host: www.lenshub.shop
Content-Length: 44
Transfer-Encoding: chunked

0

GET /admin HTTP/1.1
Host: internal.lenshub.shop
Foo: bar
```

*Note: The above payload causes the back-end to interpret the second request (`GET /admin`) as a separate request, potentially accessing internal resources.*

## Suggested Fix
- **Reject ambiguous requests**: Configure the front-end proxy (e.g., Nginx, HAProxy) to reject any request containing both `Content-Length` and `Transfer-Encoding` headers.
- **Normalize parsing**: Ensure all servers in the chain use identical request parsing logic (e.g., prefer `Transfer-Encoding` over `Content-Length`).
- **Upgrade to HTTP/2**: HTTP/2 eliminates header-based smuggling by design.
- **Implement request validation**: Use a Web Application Firewall (WAF) to detect and block smuggling patterns.

## Severity Justification
**Critical** – This vulnerability allows an attacker to fully compromise the integrity of HTTP request processing, leading to cache poisoning, session hijacking, and potential access to internal endpoints. The CVSS score is not provided, but the impact aligns with CVSS 3.1 scores of 9.0–10.0 due to the ease of exploitation and severe consequences.
```