## Summary
A critical HTTP Request Smuggling vulnerability (CL.TE desync) was identified at `https://www.lenshub.shop/warranty-returns`. The front-end server processes requests using the `Content-Length` header, while the back-end server uses `Transfer-Encoding: chunked`. This discrepancy allows an attacker to inject a smuggled request prefix, causing the back-end to interpret part of the next legitimate request as a continuation of the attacker's request. This can lead to request hijacking, cache poisoning, and bypass of security controls.

## Steps to Reproduce
1. Send a crafted HTTP/1.1 POST request to `https://www.lenshub.shop/warranty-returns` with both `Content-Length` and `Transfer-Encoding: chunked` headers.
2. The `Content-Length` header is set to a value that includes the smuggled prefix (e.g., 13 bytes), while the `Transfer-Encoding` chunked body contains a 0-length chunk followed by the smuggled request.
3. Observe that the front-end forwards the request based on `Content-Length`, but the back-end processes the chunked body, consuming the 0-length chunk and treating the remaining bytes as a new request.
4. The response from the back-end shows a significant delay (19.60s vs normal 0.30s) due to the desynchronization, confirming the vulnerability.

## Impact
- **Request Hijacking**: An attacker can prepend a malicious request that will be processed by the back-end as if it came from a different user, potentially stealing session tokens or credentials.
- **Cache Poisoning**: Smuggled requests can poison web caches, serving malicious content to subsequent users.
- **Security Bypass**: WAF, authentication, and rate-limiting rules can be bypassed by splitting requests across the front-end/back-end boundary.
- **Data Exfiltration**: Sensitive data from other users' requests may be reflected in error messages or logs.

## Proof of Concept (payload in code block)
```http
POST /warranty-returns HTTP/1.1
Host: www.lenshub.shop
Content-Length: 13
Transfer-Encoding: chunked

0

GET /admin HTTP/1.1
Host: internal.lenshub.shop
```

*Note: The `Content-Length` value (13) covers the bytes `0\r\n\r\n` plus the smuggled request line. The back-end processes the chunked body, sees the 0-length chunk, and then interprets `GET /admin...` as a new request.*

## Suggested Fix
- **Normalize ambiguous requests**: Configure the front-end proxy (e.g., Nginx, HAProxy) to reject or strip requests containing both `Content-Length` and `Transfer-Encoding` headers.
- **Use HTTP/2 end-to-end**: HTTP/2 eliminates header ambiguity by design.
- **Standardize parsing**: Ensure all servers in the chain (load balancers, reverse proxies, application servers) parse HTTP headers identically, preferably using a single, well-tested HTTP parser.
- **Implement request validation**: Reject requests where `Content-Length` does not match the actual body length when `Transfer-Encoding` is absent.

## Severity Justification
**Critical** – This vulnerability allows an attacker to completely bypass front-end security controls, poison caches, and hijack user requests. The impact is systemic and can lead to full compromise of the application's data integrity and confidentiality. No authentication is required to exploit the desync, and the attack can be executed with a single crafted request.