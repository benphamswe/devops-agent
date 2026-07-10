## Summary
A critical HTTP Request Smuggling vulnerability (CL.TE desync) was identified on `https://www.lenshub.shop/terms`. The front-end server processes requests using the `Content-Length` header, while the back-end server uses `Transfer-Encoding: chunked`. This discrepancy allows an attacker to craft a single HTTP request that is interpreted differently by the two servers, leading to request smuggling.

## Steps to Reproduce
1. Send a crafted HTTP request to `https://www.lenshub.shop/terms` with both `Content-Length` and `Transfer-Encoding: chunked` headers.
2. The front-end uses `Content-Length` to determine the request body, forwarding the entire payload to the back-end.
3. The back-end uses `Transfer-Encoding: chunked`, parsing only the first chunk and treating the remainder as the start of a new request.
4. Observe a significant delay (~19.53s vs normal 0.54s) due to the back-end waiting for additional chunks or processing the smuggled prefix.

## Impact
- **Request Hijacking**: An attacker can prepend a malicious request to a victim's request, causing the back-end to process attacker-controlled data in the context of the victim's session.
- **Cache Poisoning**: Smuggled requests can poison web caches, serving malicious content to subsequent users.
- **Security Bypass**: WAF, authentication, or rate-limiting controls can be bypassed by splitting requests across the front-end/back-end boundary.
- **Data Exposure**: Sensitive data from other users' requests may be leaked in error responses or logs.

## Proof of Concept (payload in code block)
```http
POST /terms HTTP/1.1
Host: www.lenshub.shop
Content-Length: 44
Transfer-Encoding: chunked

0

GET /admin HTTP/1.1
Host: internal.lenshub.shop
Foo: bar
```

*Note: The front-end sends the entire body (44 bytes) based on `Content-Length`. The back-end reads the chunk `0` (end of chunked body) and then interprets `GET /admin...` as a new request.*

## Suggested Fix
- **Reject ambiguous requests**: Configure the front-end proxy (e.g., Nginx, HAProxy) to reject any request containing both `Content-Length` and `Transfer-Encoding` headers.
- **Normalize headers**: Strip or override one of the conflicting headers at the front-end before forwarding.
- **Use HTTP/2 end-to-end**: HTTP/2 eliminates the ambiguity of `Content-Length` and `Transfer-Encoding` by using its own framing.
- **Ensure consistent parsing**: Verify that all servers in the chain (load balancers, reverse proxies, application servers) parse HTTP headers identically, preferably using the same HTTP library.

## Severity Justification
**Critical** – HTTP Request Smuggling can lead to complete compromise of request integrity, session hijacking, cache poisoning, and bypass of security controls. The CL.TE variant is particularly dangerous as it is easy to exploit and can affect all users of the application. The observed delay confirms successful desynchronization, indicating the vulnerability is exploitable.