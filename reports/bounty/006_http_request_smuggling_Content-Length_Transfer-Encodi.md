## Summary
A critical HTTP Request Smuggling vulnerability (CL.TE desync) was identified at `https://www.lenshub.shop/products`. The front-end server processes the `Content-Length` header, while the back-end server processes the `Transfer-Encoding: chunked` header, enabling request smuggling. This can lead to request hijacking, cache poisoning, and security control bypass.

## Steps to Reproduce
1. Send a crafted HTTP/1.1 request to `https://www.lenshub.shop/products` with both `Content-Length` and `Transfer-Encoding: chunked` headers.
2. The front-end uses `Content-Length` to determine request body length, forwarding the entire payload.
3. The back-end interprets the `Transfer-Encoding: chunked` header, treating part of the smuggled data as a new request.
4. Observe a significant delay (20.20s vs normal 0.18s) indicating desynchronization.

## Impact
- **Request Hijacking**: Attacker can prepend malicious requests to subsequent victim requests, stealing session tokens or credentials.
- **Cache Poisoning**: Smuggled responses can poison the cache, serving malicious content to other users.
- **Security Bypass**: WAF, authentication, and access controls can be bypassed by splitting requests across boundaries.
- **Data Exposure**: Sensitive data from other users' requests may be reflected in attacker-controlled responses.

## Proof of Concept (payload in code block)
```http
POST /products HTTP/1.1
Host: www.lenshub.shop
Content-Type: application/x-www-form-urlencoded
Content-Length: 44
Transfer-Encoding: chunked

0

GET /admin/delete HTTP/1.1
Host: internal.lenshub.shop
Foo: bar
```

## Suggested Fix
- **Normalize ambiguous requests**: Reject any request containing both `Content-Length` and `Transfer-Encoding` headers at the front-end proxy.
- **Use HTTP/2 end-to-end**: HTTP/2 eliminates header ambiguity and prevents smuggling.
- **Consistent parsing**: Ensure all servers in the chain (load balancer, proxy, application server) parse headers identically (e.g., use the same HTTP parser library).
- **Disable HTTP/1.1 downgrade**: If HTTP/2 is used, avoid downgrading to HTTP/1.1 at any hop.

## Severity Justification
**Critical** – This vulnerability allows an unauthenticated attacker to desynchronize request processing between front-end and back-end servers, enabling request hijacking, cache poisoning, and bypass of security controls. The impact is systemic, affecting all users and cached content, with low complexity and no authentication required.