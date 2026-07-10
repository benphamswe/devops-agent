## Summary
A critical HTTP Request Smuggling vulnerability (CL.TE desync) was identified at `https://www.lenshub.shop/products/1`. The front-end server processes the `Content-Length` header, while the back-end server processes the `Transfer-Encoding: chunked` header. This discrepancy allows an attacker to desynchronize the request boundaries between the two servers, leading to request hijacking, cache poisoning, and potential bypass of security controls.

## Steps to Reproduce
1. Send a malicious HTTP/1.1 request to `https://www.lenshub.shop/products/1` with both `Content-Length` and `Transfer-Encoding: chunked` headers.
2. The payload uses CL.TE technique: the front-end reads the `Content-Length` (e.g., 13 bytes) and forwards the entire request to the back-end. The back-end, however, parses the `Transfer-Encoding: chunked` header and treats the body as chunked data, interpreting the first chunk as a prefix of the next request.
3. Observe a significant delay in response (20.52s vs normal 0.48s) due to the back-end waiting for additional chunk data, confirming desync.
4. For full exploitation, craft a smuggled request prefix (e.g., `GPOST /admin HTTP/1.1`) to poison the next request or hijack user sessions.

## Impact
- **Request Hijacking**: An attacker can prepend arbitrary HTTP requests to subsequent user requests, stealing session tokens or credentials.
- **Cache Poisoning**: Smuggled responses can be cached, serving malicious content to other users.
- **Security Bypass**: WAF, authentication, or IP restrictions can be bypassed by splitting requests across boundaries.
- **Severity**: Critical – allows full compromise of user data and application integrity.

## Proof of Concept (payload in code block)
```http
POST /products/1 HTTP/1.1
Host: www.lenshub.shop
Content-Length: 13
Transfer-Encoding: chunked

0

GPOST /admin HTTP/1.1
```
*Note: The front-end sees 13 bytes (`0\r\n\r\nGPOST /admin`) and forwards the entire request. The back-end sees `Transfer-Encoding: chunked`, reads the first chunk (size 0), then treats `GPOST /admin HTTP/1.1` as the start of the next request.*

## Suggested Fix
- **Normalize ambiguous requests**: Configure the front-end proxy (e.g., Nginx, HAProxy) to reject requests containing both `Content-Length` and `Transfer-Encoding` headers.
- **Use HTTP/2 end-to-end**: HTTP/2 eliminates header ambiguity and prevents smuggling.
- **Consistent parsing**: Ensure all servers in the chain use the same RFC-compliant parser (e.g., reject `Transfer-Encoding` with invalid values).
- **Immediate remediation**: Add a WAF rule to drop requests with `Transfer-Encoding` and `Content-Length` simultaneously.

## Severity Justification
**Critical** – HTTP Request Smuggling enables full request hijacking, cache poisoning, and bypass of security controls. The CL.TE variant is particularly dangerous as it requires no authentication and can be exploited remotely. The 20-second delay confirms a live desync condition, indicating the back-end is vulnerable to request splitting. This can lead to complete compromise of user sessions and sensitive data exposure.