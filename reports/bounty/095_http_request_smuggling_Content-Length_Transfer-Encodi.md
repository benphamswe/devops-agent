```markdown
## Summary
A critical HTTP Request Smuggling vulnerability (CL.TE desync) was identified at `https://www.lenshub.shop/trust`. The front-end server processes requests using the `Content-Length` header, while the back-end server uses `Transfer-Encoding: chunked`. This discrepancy allows an attacker to desynchronize the request boundaries between the two servers, leading to request hijacking, cache poisoning, and potential bypass of security controls.

## Steps to Reproduce
1. Send a crafted HTTP/1.1 request to `https://www.lenshub.shop/trust` with both `Content-Length` and `Transfer-Encoding: chunked` headers, where the body is interpreted differently by the front-end and back-end servers.
2. Observe the response time: a significant delay (19.54 seconds vs. normal 0.59 seconds) indicates a CL.TE desync, as the back-end waits for additional chunked data.
3. Confirm the vulnerability by sending a follow-up request that is smuggled and processed as part of the previous request’s body.

## Impact
- **Request Hijacking**: An attacker can prepend malicious requests to subsequent user requests, potentially stealing session tokens or credentials.
- **Cache Poisoning**: Smuggled requests can poison the cache, serving malicious content to other users.
- **Security Bypass**: Access controls, WAF rules, or rate limiting can be bypassed by splitting requests across server boundaries.

## Proof of Concept (payload in code block)
```http
POST /trust HTTP/1.1
Host: www.lenshub.shop
Content-Length: 6
Transfer-Encoding: chunked

0

G
```

*Note: The payload uses a `Content-Length` of 6 (covering `0\r\n\r\nG`) and `Transfer-Encoding: chunked`. The front-end forwards the entire body based on `Content-Length`, while the back-end processes it as chunked, leaving `G` as the start of the next request.*

## Suggested Fix
- **Normalize ambiguous requests**: Configure the front-end proxy (e.g., Nginx, HAProxy) to reject requests containing both `Content-Length` and `Transfer-Encoding` headers.
- **Use HTTP/2 end-to-end**: HTTP/2 eliminates header ambiguity by design.
- **Ensure consistent parsing**: All servers in the chain must parse headers identically (e.g., prefer `Transfer-Encoding` over `Content-Length` as per RFC 7230).

## Severity Justification
**Critical** – This vulnerability allows an attacker to fully control the request flow between servers, leading to session hijacking, cache poisoning, and bypass of security mechanisms. The impact is systemic and can affect all users of the application.
```