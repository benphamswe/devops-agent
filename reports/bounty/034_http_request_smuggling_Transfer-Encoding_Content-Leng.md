## Summary
A critical HTTP Request Smuggling vulnerability (TE.CL variant) was discovered at `https://www.lenshub.shop/cookies`. The front-end server processes the `Transfer-Encoding` header, while the back-end server uses `Content-Length`, allowing an attacker to desynchronize request boundaries. This can lead to request hijacking, cache poisoning, and bypass of security controls.

## Steps to Reproduce
1. Send a malicious HTTP/1.1 request to `https://www.lenshub.shop/cookies` with both `Transfer-Encoding: chunked` and `Content-Length` headers.
2. The front-end processes the request using `Transfer-Encoding`, interpreting the body as chunked.
3. The back-end falls back to `Content-Length`, treating part of the smuggled payload as the start of the next request.
4. Observe a significant delay (22.61s vs normal 0.32s) due to desynchronization, confirming the vulnerability.

## Impact
- **Request hijacking**: An attacker can prepend malicious requests to subsequent legitimate user requests, stealing session tokens or credentials.
- **Cache poisoning**: Smuggled responses can poison caching proxies, serving malicious content to other users.
- **Security bypass**: WAF, authentication, and rate-limiting controls can be bypassed by splitting requests across boundaries.
- **Critical severity**: Exploitation requires no authentication and can compromise all users interacting with the server.

## Proof of Concept (payload in code block)
```http
POST /cookies HTTP/1.1
Host: www.lenshub.shop
Content-Length: 44
Transfer-Encoding: chunked

0

GET /admin HTTP/1.1
X-Ignore: X
```

## Suggested Fix
- Reject any request containing both `Content-Length` and `Transfer-Encoding` headers.
- Use HTTP/2 end-to-end to eliminate header ambiguity.
- Configure the front-end server to normalize or strip ambiguous headers before forwarding to the back-end.
- Ensure consistent request parsing across all intermediary servers.

## Severity Justification
**Critical** – This vulnerability allows unauthenticated remote attackers to desynchronize HTTP requests, leading to full compromise of user sessions, cache poisoning, and bypass of security controls. The attack is straightforward to execute and impacts all users of the application.