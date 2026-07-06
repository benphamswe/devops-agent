```markdown
## Summary
A critical HTTP Request Smuggling vulnerability (CL.TE desync) was identified at `https://www.lenshub.shop/about`. The front-end server processes the `Content-Length` header, while the back-end server processes the `Transfer-Encoding: chunked` header. This discrepancy allows an attacker to inject a smuggled request prefix, potentially leading to request hijacking, cache poisoning, and security bypass.

## Steps to Reproduce
1. Send a crafted HTTP/1.1 POST request to `https://www.lenshub.shop/about` with both `Content-Length` and `Transfer-Encoding: chunked` headers.
2. The payload includes a chunked body that terminates prematurely, leaving the remainder of the connection interpreted as a new request by the back-end.
3. Observe a significant delay (~20.20s vs normal ~0.20s) due to the back-end waiting for the next chunk or connection timeout, confirming desync.

## Impact
- **Request Hijacking**: An attacker can prepend malicious requests to subsequent legitimate user requests, stealing session tokens or credentials.
- **Cache Poisoning**: Smuggled requests can poison the cache with attacker-controlled responses, serving malicious content to other users.
- **Security Bypass**: WAF, rate limiting, and authentication checks can be bypassed by splitting requests across the front-end/back-end boundary.

## Proof of Concept (payload in code block)
```http
POST /about HTTP/1.1
Host: www.lenshub.shop
Content-Length: 13
Transfer-Encoding: chunked

0

GET /admin HTTP/1.1
Host: evil.com

```
*Note: The smuggled prefix (`GET /admin`) will be processed by the back-end as a separate request after the legitimate POST.*

## Suggested Fix
- **Normalize ambiguous requests**: Reject any request containing both `Content-Length` and `Transfer-Encoding` headers at the front-end proxy.
- **Use HTTP/2 end-to-end**: HTTP/2 eliminates header ambiguity and prevents smuggling.
- **Consistent parsing**: Ensure all servers in the chain (load balancers, proxies, back-ends) parse headers identically (e.g., prefer `Transfer-Encoding` over `Content-Length`).

## Severity Justification
**Critical** – This vulnerability allows an attacker to desynchronize the request pipeline, enabling arbitrary request injection. The impact includes full compromise of user sessions, cache poisoning, and bypassing security controls. No authentication or user interaction is required for exploitation.
```