## Summary
A critical HTTP Request Smuggling vulnerability (CL.TE desync) was discovered at `https://www.lenshub.shop/cookies`. The front-end server processes the `Content-Length` header, while the back-end processes `Transfer-Encoding: chunked`, enabling request smuggling. This allows an attacker to poison caches, hijack user requests, or bypass security controls.

## Steps to Reproduce
1. Send a crafted HTTP request to the vulnerable endpoint with both `Content-Length` and `Transfer-Encoding: chunked` headers.
2. Observe a significant delay (20.21s vs normal 0.19s) indicating a desync.
3. Inject a smuggled prefix request that will be parsed as the start of the next request by the back-end.
4. Verify cache poisoning or request hijacking by observing subsequent user requests being affected.

## Impact
- **Cache Poisoning**: Attacker can poison reverse proxy caches to serve malicious content to other users.
- **Request Hijacking**: Attacker can steal or modify other users' requests and responses.
- **Security Bypass**: WAF, authentication, or rate-limiting controls can be bypassed by smuggling requests past the front-end.
- **Session Hijacking**: User sessions and CSRF tokens can be intercepted.

## Proof of Concept (payload in code block)
```http
POST /cookies HTTP/1.1
Host: www.lenshub.shop
Content-Type: application/x-www-form-urlencoded
Content-Length: 44
Transfer-Encoding: chunked

0

GET /admin HTTP/1.1
X-Ignore: X
```

## Suggested Fix
- Reject any request containing both `Content-Length` and `Transfer-Encoding` headers at the front-end proxy.
- Normalize ambiguous requests by stripping or ignoring one header consistently.
- Upgrade to HTTP/2 end-to-end to eliminate header-based smuggling vectors.
- Ensure all intermediary servers (load balancers, reverse proxies, back-ends) parse headers identically.

## Severity Justification
**Critical** – This vulnerability enables full request desynchronization, leading to cache poisoning, request hijacking, and bypass of security controls. The attack is remotely exploitable without authentication and can affect all users of the application.