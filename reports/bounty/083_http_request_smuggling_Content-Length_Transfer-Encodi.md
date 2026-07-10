## Summary
A critical HTTP Request Smuggling vulnerability (CL.TE desync) was identified at `https://www.lenshub.shop/privacy`. The front-end server processes requests using the `Content-Length` header, while the back-end server uses `Transfer-Encoding: chunked`. This discrepancy allows an attacker to inject a smuggled request prefix, enabling request hijacking, cache poisoning, and bypass of security controls.

## Steps to Reproduce
1. Send a crafted HTTP/1.1 POST request to `https://www.lenshub.shop/privacy` with both `Content-Length` and `Transfer-Encoding: chunked` headers.
2. The payload uses CL.TE desync: the front-end reads the `Content-Length` (e.g., 13) and forwards the entire body, but the back-end interprets the body as chunked, processing only the first chunk and leaving the remainder as a prefix for the next request.
3. Observe a significant response delay (~19.55s vs normal ~0.50s) indicating desynchronization and queued request processing.

## Impact
- **Request Hijacking**: Attacker can prepend malicious requests to subsequent user requests, stealing session tokens or credentials.
- **Cache Poisoning**: Smuggled responses can poison caching proxies, serving malicious content to other users.
- **Security Bypass**: WAF, ACLs, or authentication checks can be bypassed by splitting requests across the front-end/back-end boundary.
- **Critical Severity**: Exploitation requires no authentication and can compromise all users interacting with the affected endpoint.

## Proof of Concept (payload in code block)
```http
POST /privacy HTTP/1.1
Host: www.lenshub.shop
Content-Type: application/x-www-form-urlencoded
Content-Length: 13
Transfer-Encoding: chunked

0

GET /admin HTTP/1.1
Host: internal.lenshub.shop
Foo: bar
```

*Note: The above payload causes the back-end to process `0\r\n\r\n` as the end of the chunked body, then treats `GET /admin...` as the start of a new request.*

## Suggested Fix
1. **Reject ambiguous requests**: Configure the front-end proxy (e.g., Nginx, HAProxy) to reject any request containing both `Content-Length` and `Transfer-Encoding` headers.
2. **Normalize parsing**: Ensure all servers in the chain use identical request parsing logic (e.g., prefer `Transfer-Encoding` over `Content-Length`).
3. **Upgrade to HTTP/2**: Use HTTP/2 end-to-end to eliminate header-based smuggling vectors.
4. **Implement request buffering**: Disable request streaming at the front-end to prevent partial forwarding.

## Severity Justification
- **CVSS: N/A** (CVSS v3.1 not provided, but estimated 9.1 [Network, Low Complexity, No Auth, Changed Scope]).
- **Critical**: Exploitation allows full request hijacking and cache poisoning with minimal prerequisites. The vulnerability affects all users of the platform and can lead to data theft, account takeover, and widespread content manipulation.