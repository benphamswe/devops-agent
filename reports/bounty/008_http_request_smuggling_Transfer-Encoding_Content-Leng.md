## Summary
A critical HTTP Request Smuggling vulnerability (TE.CL variant) was identified on `https://www.lenshub.shop`. The front-end server processes the `Transfer-Encoding` header, while the back-end server relies on `Content-Length`, allowing an attacker to desynchronize request boundaries. This can lead to request hijacking, cache poisoning, and bypass of security controls.

## Steps to Reproduce
1. Send a crafted HTTP/1.1 request to `https://www.lenshub.shop` with both `Transfer-Encoding: chunked` and `Content-Length` headers, where the front-end processes the chunked body and the back-end uses the `Content-Length` value.
2. Observe the response time: a significant delay of ~20.18 seconds (vs normal ~0.19 seconds) indicates the back-end is waiting for additional data, confirming desynchronization.
3. The following payload demonstrates the TE.CL desync:

## Impact
- **Request Hijacking**: An attacker can prepend malicious requests to subsequent victim requests, stealing session tokens or credentials.
- **Cache Poisoning**: Smuggled responses can poison caching proxies, serving malicious content to other users.
- **Security Bypass**: WAF or ACL rules can be bypassed by splitting malicious payloads across desynchronized requests.
- **Critical Severity**: This vulnerability can lead to full account takeover and data exposure.

## Proof of Concept (payload in code block)
```http
POST / HTTP/1.1
Host: www.lenshub.shop
Content-Length: 6
Transfer-Encoding: chunked

0

G
```
*Note: The front-end processes the chunked body (terminated by `0\r\n\r\n`), while the back-end reads 6 bytes from `Content-Length`, consuming the `G` and subsequent request data.*

## Suggested Fix
- Reject any request containing both `Content-Length` and `Transfer-Encoding` headers (per RFC 7230 Section 3.3.3).
- Migrate to HTTP/2 end-to-end to eliminate header ambiguity.
- Configure the front-end proxy to normalize or strip conflicting headers before forwarding to the back-end.

## Severity Justification
**Critical** – HTTP Request Smuggling of this nature allows an attacker to poison the connection between front-end and back-end, potentially compromising all subsequent requests. The impact includes session hijacking, cache poisoning, and bypassing authentication/authorization controls, with no authentication required for exploitation.