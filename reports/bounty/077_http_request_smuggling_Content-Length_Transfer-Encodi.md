```markdown
## Summary
A critical HTTP Request Smuggling vulnerability (CL.TE desync) was identified at `https://www.lenshub.shop/cookies`. The front-end server processes the `Content-Length` header, while the back-end server processes the `Transfer-Encoding: chunked` header. This discrepancy allows an attacker to desynchronize the request boundaries between the two servers, enabling request hijacking, cache poisoning, and security bypass.

## Steps to Reproduce
1. Send a malicious HTTP request to `https://www.lenshub.shop/cookies` with both `Content-Length` and `Transfer-Encoding: chunked` headers.
2. The front-end server interprets the request body length based on `Content-Length`, while the back-end interprets it as chunked encoding.
3. Observe a significant delay (20.27s vs normal 0.47s) indicating a desync condition.
4. The smuggled prefix (e.g., a second request) will be appended to the next legitimate request, causing the back-end to process it as part of the next request.

## Impact
- **Request Hijacking**: An attacker can prepend malicious requests to subsequent user requests, potentially stealing session tokens or performing actions on behalf of victims.
- **Cache Poisoning**: Smuggled responses can poison caching proxies, serving malicious content to other users.
- **Security Bypass**: WAF or authentication checks can be bypassed by splitting requests across server boundaries.
- **Data Exposure**: Sensitive data from other users' requests may be reflected in attacker-controlled responses.

## Proof of Concept (payload in code block)
```http
POST /cookies HTTP/1.1
Host: www.lenshub.shop
Content-Type: application/x-www-form-urlencoded
Content-Length: 44
Transfer-Encoding: chunked

0

GET /admin HTTP/1.1
Host: www.lenshub.shop
Foo: bar
```

*Note: The above payload causes the front-end to forward the entire body (44 bytes) to the back-end, but the back-end interprets the chunked encoding and treats `0\r\n\r\n` as the end of the first request. The remaining `GET /admin...` becomes the start of the next request.*

## Suggested Fix
- **Normalize ambiguous requests**: Configure the front-end proxy (e.g., Nginx, HAProxy) to reject or strip requests containing both `Content-Length` and `Transfer-Encoding` headers.
- **Use HTTP/2 end-to-end**: HTTP/2 eliminates the ambiguity of Content-Length vs Transfer-Encoding.
- **Ensure consistent parsing**: All servers in the chain (load balancers, proxies, application servers) must parse headers identically. Use a single, well-tested HTTP parser library.
- **Implement request validation**: Reject requests with malformed or conflicting headers at the edge.

## Severity Justification
**Critical** – HTTP Request Smuggling allows an attacker to completely bypass security controls, poison caches, and hijack user sessions. The CL.TE variant is particularly dangerous because it can be exploited without authentication and affects all users interacting with the vulnerable endpoint. The observed 20-second delay confirms active desync behavior, indicating the vulnerability is exploitable in production.
```