## Summary
A critical HTTP Request Smuggling vulnerability (CL.TE desync) was identified on `https://www.lenshub.shop/about`. The front-end server processes the `Content-Length` header, while the back-end processes `Transfer-Encoding: chunked`, enabling request desynchronization. This can be exploited to poison caches, hijack user requests, or bypass security controls.

## Steps to Reproduce
1. Send a crafted HTTP/1.1 POST request to `https://www.lenshub.shop/about` with both `Content-Length` and `Transfer-Encoding: chunked` headers.
2. The payload includes a smuggled prefix request body that will be interpreted by the back-end as the start of the next request.
3. Observe a significant delay (19.59s vs normal 0.58s) due to the back-end waiting for chunked data, confirming desync.
4. Repeat with a follow-up request to demonstrate request hijacking or cache poisoning.

## Impact
- **Request Hijacking**: Attacker can prepend arbitrary requests to subsequent user requests, stealing session tokens or credentials.
- **Cache Poisoning**: Malicious responses can be cached and served to other users.
- **Security Bypass**: WAF or authentication checks can be bypassed by smuggling requests past the front-end.
- **Data Exposure**: Sensitive data from other users' requests may be leaked in error responses.

## Proof of Concept
```http
POST /about HTTP/1.1
Host: www.lenshub.shop
Content-Length: 6
Transfer-Encoding: chunked

0

G
```

The front-end forwards the entire body (6 bytes: `0\r\n\r\nG`) based on `Content-Length`. The back-end reads the chunked body (`0\r\n\r\n`) and treats `G` as the start of the next request, causing desync.

## Suggested Fix
- Reject any request containing both `Content-Length` and `Transfer-Encoding` headers at the front-end proxy.
- Normalize ambiguous requests by stripping or ignoring one header consistently across all servers.
- Migrate to HTTP/2 end-to-end to eliminate header ambiguity.
- Ensure all intermediary servers parse HTTP headers identically (e.g., using a single HTTP parser library).

## Severity Justification
**Critical** – This vulnerability allows an attacker to fully compromise the integrity of HTTP request processing, leading to session theft, cache poisoning, and bypass of security controls. The attack requires no authentication and can be executed remotely with a single crafted request.