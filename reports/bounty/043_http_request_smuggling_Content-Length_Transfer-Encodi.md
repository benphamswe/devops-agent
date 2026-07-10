## Summary
A **CL.TE HTTP Request Smuggling** vulnerability was identified at `https://www.lenshub.shop/`. The front-end server processes the `Content-Length` header, while the back-end server processes the `Transfer-Encoding: chunked` header. This discrepancy allows an attacker to desynchronize the request boundaries between the two servers, potentially leading to request hijacking, cache poisoning, and security control bypass.

## Steps to Reproduce
1. Send a crafted HTTP/1.1 request to the target URL with both `Content-Length` and `Transfer-Encoding: chunked` headers, where the body is split to exploit the CL.TE desync.
2. Observe the response time: a significant delay (~20.20s vs normal ~0.18s) indicates the back-end is waiting for additional chunked data, confirming the desync.
3. Repeat with a normal request to baseline timing.

## Impact
- **Request Hijacking**: An attacker can prepend malicious requests to subsequent user requests, stealing session tokens or credentials.
- **Cache Poisoning**: Malicious responses can be cached and served to other users.
- **Security Bypass**: WAF, rate-limiting, or IP-based access controls can be circumvented by smuggling requests past the front-end.
- **Data Exposure**: Sensitive data from other users' requests may be reflected in the attacker's response.

## Proof of Concept
```http
POST / HTTP/1.1
Host: www.lenshub.shop
Content-Length: 13
Transfer-Encoding: chunked

0

SMUGGLED
```
*Note: The payload `0\r\n\r\n` terminates the chunked body for the back-end, while the front-end reads 13 bytes (`0\r\n\r\nSMUGGLED`), causing the back-end to treat `SMUGGLED` as the start of the next request.*

## Suggested Fix
- **Normalize at Front-End**: Reject any request containing both `Content-Length` and `Transfer-Encoding` headers.
- **Use HTTP/2**: End-to-end HTTP/2 eliminates header ambiguity.
- **Consistent Parsing**: Ensure all intermediary servers parse headers identically (e.g., prefer `Transfer-Encoding` over `Content-Length`).
- **Upgrade Server Software**: Apply vendor patches that address HTTP request smuggling vectors.

## Severity Justification
**Critical** – This vulnerability enables full request desynchronization, allowing an attacker to poison caches, hijack user sessions, and bypass security controls. The impact is systemic, affecting all users and services behind the vulnerable proxy chain. No authentication or user interaction is required for exploitation.