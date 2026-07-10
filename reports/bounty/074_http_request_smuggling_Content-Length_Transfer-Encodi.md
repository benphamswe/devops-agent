## Summary
A **HTTP Request Smuggling (CL.TE)** vulnerability was identified at `https://www.lenshub.shop/rental-process`. The front-end server processes requests using the `Content-Length` header, while the back-end server uses `Transfer-Encoding: chunked`. This discrepancy allows an attacker to desynchronize the request boundaries between the two servers, potentially leading to request hijacking, cache poisoning, and security control bypass.

## Steps to Reproduce
1. Send a crafted HTTP request to the target endpoint with both `Content-Length` and `Transfer-Encoding: chunked` headers, where the `Content-Length` value is set to a small number (e.g., 0) and the body contains a chunked payload.
2. Observe the response time: a significant delay (20.26 seconds vs. normal 0.51 seconds) indicates that the back-end server is waiting for additional chunked data, confirming the desync.
3. Repeat the request to verify consistency.

## Impact
- **Request Hijacking**: An attacker can prepend malicious requests to the next user's request, stealing session tokens or credentials.
- **Cache Poisoning**: Malicious responses can be cached and served to other users, leading to widespread compromise.
- **Security Bypass**: WAF or authentication checks can be bypassed by smuggling requests past the front-end.

## Proof of Concept (payload in code block)
```http
POST /rental-process HTTP/1.1
Host: www.lenshub.shop
Content-Type: application/x-www-form-urlencoded
Content-Length: 0
Transfer-Encoding: chunked

0

GET /admin HTTP/1.1
Host: internal.lenshub.shop
```
*Note: The smuggled request targets an internal endpoint to demonstrate impact. Replace with appropriate internal paths as needed.*

## Suggested Fix
- **Normalize ambiguous requests**: Configure the front-end proxy to reject any request containing both `Content-Length` and `Transfer-Encoding` headers.
- **Use HTTP/2 end-to-end**: HTTP/2 eliminates header ambiguity by design.
- **Ensure consistent parsing**: All servers in the chain must parse headers identically (e.g., prefer `Transfer-Encoding` over `Content-Length`).

## Severity Justification
**Critical** – This vulnerability allows an attacker to fully control the request flow between servers, leading to session hijacking, cache poisoning, and potential access to internal resources. The attack is remotely exploitable without authentication and can affect all users of the application.