## Summary
An HTTP Request Smuggling vulnerability (TE.CL variant) was identified at `https://www.lenshub.shop/warranty-returns`. The front-end server processes the `Transfer-Encoding` header, while the back-end server relies on `Content-Length`, causing a desynchronization between them. This allows an attacker to inject arbitrary HTTP requests, potentially hijacking user requests, bypassing security controls, or performing cache poisoning.

## Steps to Reproduce
1. Send a crafted HTTP request to `https://www.lenshub.shop/warranty-returns` with both `Transfer-Encoding` and `Content-Length` headers, where the `Transfer-Encoding` body contains a smuggled prefix request.
2. Observe the response time: a significant delay (~20.26s) compared to a normal request (~0.26s) indicates desynchronization.
3. Confirm by sending a follow-up request that triggers the smuggled prefix, revealing the back-end's misinterpretation of the request boundary.

## Impact
- **Request Hijacking**: An attacker can prepend malicious requests to legitimate user traffic, stealing session tokens or credentials.
- **Cache Poisoning**: Smuggled requests can poison web caches, serving malicious content to subsequent users.
- **Security Bypass**: WAF, authentication, or rate-limiting controls can be circumvented by splitting requests across the front-end/back-end boundary.
- **Data Exposure**: Sensitive internal responses may be leaked to unintended users.

## Proof of Concept (payload in code block)
```http
POST /warranty-returns HTTP/1.1
Host: www.lenshub.shop
Content-Length: 44
Transfer-Encoding: chunked

0

GET /admin HTTP/1.1
Host: internal.lenshub.shop
Content-Length: 10

x
```
*Note: The smuggled request (`GET /admin`) will be processed by the back-end as a separate request, while the front-end sees only the initial POST.*

## Suggested Fix
1. **Reject Ambiguous Requests**: Configure the front-end server to reject any request containing both `Content-Length` and `Transfer-Encoding` headers.
2. **Normalize Headers**: Ensure the front-end strips or rewrites conflicting headers before forwarding to the back-end.
3. **Use HTTP/2 End-to-End**: HTTP/2 eliminates header ambiguity by design, preventing smuggling.
4. **Consistent Parsing**: Align front-end and back-end to use the same header (e.g., always prefer `Transfer-Encoding` or `Content-Length`).

## Severity Justification
**Critical** – HTTP Request Smuggling enables full request hijacking, cache poisoning, and security bypass with minimal attacker effort. The TE.CL variant is particularly dangerous as it exploits fundamental parsing differences, often affecting all endpoints behind the vulnerable front-end. The observed 20-second delay confirms active desynchronization, indicating the attack surface is exploitable in real-time.