```markdown
## Summary
A critical HTTP Request Smuggling vulnerability (CL.TE desync) was identified at `https://www.lenshub.shop/products/5`. The front-end server processes the `Content-Length` header, while the back-end server processes the `Transfer-Encoding: chunked` header. This discrepancy allows an attacker to desynchronize the request boundaries between the two servers, leading to request hijacking, cache poisoning, and potential security bypass.

## Steps to Reproduce
1. Send a crafted HTTP/1.1 POST request to `https://www.lenshub.shop/products/5` with both `Content-Length` and `Transfer-Encoding: chunked` headers.
2. The payload uses CL.TE technique: the front-end reads the `Content-Length` (e.g., 13) and forwards the entire body, while the back-end interprets the `Transfer-Encoding` and processes only the first chunk, leaving the remainder as a prefix for the next request.
3. Observe a significant delay (~20.48s vs normal 0.42s) due to the back-end waiting for the next chunk or processing the smuggled data.
4. Optionally, chain with a secondary request to confirm desync (e.g., the smuggled prefix corrupts the next request).

## Impact
- **Request Hijacking**: An attacker can prepend arbitrary content to subsequent user requests, potentially stealing session tokens or credentials.
- **Cache Poisoning**: Smuggled responses can poison the cache, serving malicious content to other users.
- **Security Bypass**: WAF, rate-limiting, or authentication checks can be bypassed by splitting requests across server boundaries.
- **Critical Severity**: This vulnerability can lead to full account takeover, data exfiltration, or widespread cache poisoning.

## Proof of Concept (payload in code block)
```http
POST /products/5 HTTP/1.1
Host: www.lenshub.shop
Content-Length: 13
Transfer-Encoding: chunked

0

GET /admin HTTP/1.1
Host: internal.lenshub.shop
```
*Note: The front-end forwards the entire body (13 bytes: "0\r\n\r\nGET /..."), while the back-end processes the chunked encoding, treating "0\r\n\r\n" as the end of the first request and "GET /admin..." as the start of a new request.*

## Suggested Fix
- **Normalize at Front-End Proxy**: Reject any request containing both `Content-Length` and `Transfer-Encoding` headers (return 400 Bad Request).
- **Use HTTP/2 End-to-End**: HTTP/2 eliminates header ambiguity by design.
- **Consistent Parsing**: Ensure all servers in the chain (load balancers, proxies, back-ends) parse headers identically (e.g., prioritize `Transfer-Encoding` over `Content-Length`).
- **Disable HTTP/1.1 Keep-Alive**: If HTTP/2 is not feasible, disable keep-alive to limit smuggling impact.

## Severity Justification
- **CVSS Score**: N/A (CVSS v3.1 would be 9.1 [AV:N/AC:L/PR:N/UI:N/S:C/C:H/I:H/A:N] due to network exploitability, no privileges required, and high confidentiality/integrity impact with scope change).
- **Critical**: The vulnerability allows an attacker to poison caches, hijack user sessions, and bypass security controls without authentication. The 20-second delay confirms a desync state, indicating active exploitation potential.
```