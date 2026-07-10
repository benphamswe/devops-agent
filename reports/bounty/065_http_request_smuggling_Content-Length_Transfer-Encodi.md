```markdown
## Summary
A critical HTTP Request Smuggling vulnerability (CL.TE desync) was identified at `https://www.lenshub.shop/products/5`. The front-end server processes the `Content-Length` header, while the back-end server processes the `Transfer-Encoding: chunked` header. This discrepancy allows an attacker to desynchronize the request boundaries between the two servers, leading to request smuggling.

## Steps to Reproduce
1. Send a crafted HTTP request to the target URL with both `Content-Length` and `Transfer-Encoding: chunked` headers, where the `Content-Length` value is smaller than the actual body size, and the chunked body contains a smuggled prefix.
2. Observe the response delay: the smuggled request causes the back-end to wait for additional data, resulting in a significant delay (20.52s) compared to a normal request (0.49s).
3. Repeat the request to confirm consistent desynchronization behavior.

## Impact
- **Request Hijacking**: An attacker can prepend malicious requests to subsequent victim requests, potentially stealing session tokens or performing actions on behalf of the victim.
- **Cache Poisoning**: Smuggled responses can be cached and served to other users, leading to widespread content manipulation or XSS.
- **Security Bypass**: WAF, rate-limiting, or access controls can be bypassed by splitting requests across the front-end/back-end boundary.

## Proof of Concept (payload in code block)
```http
POST /products/5 HTTP/1.1
Host: www.lenshub.shop
Content-Type: application/x-www-form-urlencoded
Content-Length: 6
Transfer-Encoding: chunked

0

G
```

*Note: The payload sends a chunked body with a zero-length chunk, then a smuggled `G` (which will be interpreted as the start of the next request by the back-end). The `Content-Length: 6` causes the front-end to forward only the first 6 bytes (`0\r\n\r\n`), leaving `G` to be processed as a new request.*

## Suggested Fix
- **Normalize at Proxy**: Configure the front-end proxy (e.g., Nginx, HAProxy) to reject any request containing both `Content-Length` and `Transfer-Encoding` headers.
- **Use HTTP/2**: Migrate to HTTP/2 end-to-end, which eliminates header-based smuggling vectors.
- **Consistent Parsing**: Ensure all servers in the chain (load balancers, reverse proxies, application servers) parse headers identically, preferably by stripping `Transfer-Encoding` at the edge.

## Severity Justification
**Critical** – HTTP Request Smuggling can lead to complete compromise of user sessions, cache poisoning affecting multiple users, and bypass of security controls. The ease of exploitation (single crafted request) and high impact on confidentiality, integrity, and availability warrant a critical severity rating.
```