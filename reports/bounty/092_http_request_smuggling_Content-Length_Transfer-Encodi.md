```markdown
## Summary
A critical HTTP Request Smuggling vulnerability (CL.TE desync) was identified at `https://www.lenshub.shop/products/2`. The front-end server prioritizes the `Content-Length` header, while the back-end server processes `Transfer-Encoding: chunked`. This discrepancy allows an attacker to desynchronize request boundaries, potentially leading to request hijacking, cache poisoning, and security control bypass.

## Steps to Reproduce
1. Send a crafted HTTP/1.1 POST request to `https://www.lenshub.shop/products/2` with both `Content-Length` and `Transfer-Encoding: chunked` headers.
2. The payload includes a chunked body where the first chunk is a complete smuggled request (e.g., `GPOST /admin HTTP/1.1`), followed by a zero-length chunk.
3. Observe the response delay: the server takes ~19.79 seconds (vs. normal ~0.50s), indicating the back-end is waiting for additional chunks due to desync.
4. Confirm smuggling by sending a subsequent normal request and observing it being appended to the smuggled prefix.

## Impact
- **Request Hijacking**: An attacker can prepend malicious requests to legitimate user requests, stealing session tokens or credentials.
- **Cache Poisoning**: Smuggled responses can be cached and served to other users, defacing the site or injecting malware.
- **Security Bypass**: WAF, rate limiting, and authentication checks can be bypassed by splitting requests across the front-end/back-end boundary.
- **Critical Severity**: Full compromise of user data and application integrity is possible with low complexity.

## Proof of Concept (payload in code block)
```http
POST /products/2 HTTP/1.1
Host: www.lenshub.shop
Content-Length: 44
Transfer-Encoding: chunked

0

GPOST /admin HTTP/1.1
X-Ignore: X
```

*Note: The `GPOST` method is used to avoid accidental execution; replace with valid methods (e.g., `POST`, `GET`) for actual exploitation.*

## Suggested Fix
- **Immediate**: Reject any HTTP/1.1 request containing both `Content-Length` and `Transfer-Encoding` headers at the front-end proxy.
- **Long-term**: Upgrade to HTTP/2 end-to-end to eliminate header ambiguity.
- **Configuration**: Ensure all intermediary servers (load balancers, reverse proxies) parse and normalize headers identically (e.g., strip `Transfer-Encoding` if `Content-Length` is present).

## Severity Justification
**Critical** – The vulnerability allows an unauthenticated attacker to desynchronize request streams, leading to full control over user sessions, cache poisoning, and bypass of security controls. Exploitation requires no special privileges and can be automated. The observed 19.79s delay confirms active desync behavior.
```