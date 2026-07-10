## Summary
A critical HTTP Request Smuggling vulnerability (CL.TE desync) was identified at `https://www.lenshub.shop/delivery-policy`. The front-end server processes the `Content-Length` header, while the back-end server processes the `Transfer-Encoding: chunked` header. This discrepancy allows an attacker to desynchronize the request boundaries between the two servers, enabling request hijacking, cache poisoning, and bypass of security controls.

## Steps to Reproduce
1. Send a crafted HTTP/1.1 POST request to `https://www.lenshub.shop/delivery-policy` with both `Content-Length` and `Transfer-Encoding: chunked` headers.
2. Observe a significant delay (~19.58s) compared to normal response time (~0.25s), indicating the back-end is waiting for additional chunked data while the front-end considers the request complete.
3. The desynchronization allows subsequent requests from other users to be appended to the smuggled prefix, leading to request hijacking.

## Impact
- **Request Hijacking**: Attacker can prepend arbitrary content to victim requests, stealing session tokens or credentials.
- **Cache Poisoning**: Malicious responses can be cached and served to other users.
- **Security Bypass**: WAF, authentication, or rate-limiting can be bypassed by smuggling requests past the front-end.
- **Data Exposure**: Sensitive data from other users' requests may be leaked.

## Proof of Concept
```http
POST /delivery-policy HTTP/1.1
Host: www.lenshub.shop
Content-Length: 6
Transfer-Encoding: chunked

0

G
```
*Note: The payload `0\r\n\r\nG` causes the front-end to forward the entire body (6 bytes: `0\r\n\r\nG`), while the back-end interprets `0\r\n\r\n` as end-of-chunks and treats `G` as the start of the next request.*

## Suggested Fix
- **Normalize ambiguous requests**: Reject any request containing both `Content-Length` and `Transfer-Encoding` headers at the front-end proxy.
- **Use HTTP/2 end-to-end**: HTTP/2 eliminates header ambiguity and prevents smuggling.
- **Consistent parsing**: Ensure all servers in the chain parse headers identically (e.g., prefer `Transfer-Encoding` over `Content-Length`).
- **Implement request validation**: Drop requests with malformed chunked encoding or conflicting headers.

## Severity Justification
**Critical** – HTTP Request Smuggling allows an attacker to poison caches, hijack user requests, and bypass security controls. The vulnerability is remotely exploitable without authentication, and the impact includes potential compromise of all users interacting with the affected endpoint.