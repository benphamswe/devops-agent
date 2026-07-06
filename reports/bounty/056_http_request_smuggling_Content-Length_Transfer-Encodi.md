## Summary
HTTP Request Smuggling (CL.TE) vulnerability discovered at `https://www.lenshub.shop/products/1`. The front-end server parses `Content-Length` while the back-end parses `Transfer-Encoding: chunked`, enabling request desync attacks. This can lead to request hijacking, cache poisoning, and security control bypass.

## Steps to Reproduce
1. Send a crafted HTTP/1.1 POST request to `https://www.lenshub.shop/products/1` with both `Content-Length` and `Transfer-Encoding: chunked` headers.
2. The request body contains a smuggled prefix (e.g., `GPOST /admin HTTP/1.1`) followed by chunked encoding.
3. Observe that the front-end forwards the entire request based on `Content-Length`, while the back-end processes only the first chunk, leaving the remainder as the next request.
4. Measure response delay: smuggled request causes a 22.87s delay vs. normal 0.40s, confirming desync.

## Impact
- **Request hijacking**: Attacker can prepend malicious requests to subsequent victim requests, stealing session tokens or performing actions as the victim.
- **Cache poisoning**: Smuggled responses can poison caching proxies, serving attacker-controlled content to other users.
- **Security bypass**: WAF, authentication, and access controls can be bypassed by splitting requests across the front-end/back-end boundary.
- **Widespread exploitation**: Any user request following the attacker's can be compromised.

## Proof of Concept (payload in code block)
```http
POST /products/1 HTTP/1.1
Host: www.lenshub.shop
Content-Type: application/x-www-form-urlencoded
Content-Length: 44
Transfer-Encoding: chunked

0

GPOST /admin HTTP/1.1
Host: attacker.com
Content-Length: 10

x
```

## Suggested Fix
- **Normalize ambiguous requests**: Reject or strip requests containing both `Content-Length` and `Transfer-Encoding` headers at the front-end proxy.
- **Use HTTP/2 end-to-end**: Eliminates header ambiguity by design.
- **Consistent parsing**: Ensure all servers in the chain (load balancers, proxies, back-ends) parse headers identically (e.g., RFC 7230 compliance).
- **Disable HTTP/1.1 downgrade**: If HTTP/2 is used, avoid downgrading to HTTP/1.1 at any hop.

## Severity Justification
**Critical** – This vulnerability allows an unauthenticated attacker to desynchronize request processing between front-end and back-end servers, leading to full request hijacking, cache poisoning, and bypass of security controls. The impact is systemic and can affect all users of the application without requiring any user interaction beyond normal browsing.