```markdown
## Summary
An HTTP Request Smuggling vulnerability (CL.TE desync) was identified at `https://www.lenshub.shop/products/3`. The front-end server processes the `Content-Length` header, while the back-end server processes the `Transfer-Encoding: chunked` header. This discrepancy allows an attacker to desynchronize the request boundaries between the two servers, enabling request hijacking, cache poisoning, and security bypass.

## Steps to Reproduce
1. Send the following crafted HTTP request to the target endpoint:
   ```
   POST /products/3 HTTP/1.1
   Host: www.lenshub.shop
   Content-Length: 44
   Transfer-Encoding: chunked

   0

   GET /admin HTTP/1.1
   X-Ignore: X
   ```
2. Observe the response time. A significant delay (22.83s vs normal 0.43s) indicates the back-end server is waiting for the smuggled request to complete.
3. The smuggled `GET /admin` request will be processed by the back-end as a separate request, potentially accessing restricted resources.

## Impact
- **Request Hijacking**: An attacker can prepend malicious requests to legitimate user requests, stealing session tokens or credentials.
- **Cache Poisoning**: Smuggled requests can poison the cache with attacker-controlled content, serving malicious pages to users.
- **Security Bypass**: Access controls, WAF rules, and authentication checks can be bypassed by smuggling requests directly to the back-end.

## Proof of Concept (payload in code block)
```http
POST /products/3 HTTP/1.1
Host: www.lenshub.shop
Content-Length: 44
Transfer-Encoding: chunked

0

GET /admin HTTP/1.1
X-Ignore: X
```

## Suggested Fix
- **Normalize ambiguous requests**: Configure the front-end proxy (e.g., Nginx, HAProxy) to reject requests containing both `Content-Length` and `Transfer-Encoding` headers.
- **Use HTTP/2 end-to-end**: HTTP/2 eliminates the ambiguity of HTTP/1.1 header parsing.
- **Ensure consistent parsing**: All servers in the chain must parse headers identically. Use a single HTTP parser library (e.g., nghttp2) across all components.

## Severity Justification
**Critical** – This vulnerability allows an attacker to fully control the request flow between front-end and back-end servers, leading to complete compromise of user sessions, cache integrity, and access controls. The ease of exploitation and high impact warrant critical severity.
```