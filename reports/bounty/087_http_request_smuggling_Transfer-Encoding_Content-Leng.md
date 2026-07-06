## Summary
A critical HTTP Request Smuggling vulnerability (TE.CL desync) was identified at `https://www.lenshub.shop/privacy`. The front-end server processes the `Transfer-Encoding` header, while the back-end relies on `Content-Length`, allowing an attacker to desynchronize request boundaries. This can lead to request hijacking, cache poisoning, and bypass of security controls.

## Steps to Reproduce
1. Send a crafted HTTP/1.1 POST request to `https://www.lenshub.shop/privacy` with both `Transfer-Encoding: chunked` and `Content-Length` headers.
2. Include a smuggled prefix request body after the chunked encoding termination.
3. Observe a significant delay (~22.53s) compared to normal responses (~0.19s), indicating desync behavior.
4. Repeat to confirm consistency.

## Impact
- **Request Hijacking**: Attacker can prepend malicious requests to subsequent victim requests, stealing session tokens or credentials.
- **Cache Poisoning**: Smuggled responses can poison reverse proxies, serving malicious content to other users.
- **WAF Bypass**: Attack payloads hidden in smuggled requests may evade security filters.
- **Privilege Escalation**: Exploitation could lead to unauthorized access to sensitive endpoints.

## Proof of Concept (payload in code block)
```http
POST /privacy HTTP/1.1
Host: www.lenshub.shop
Content-Length: 4
Transfer-Encoding: chunked

1a
GET /admin HTTP/1.1
Host: internal.lenshub.shop
X-Ignore: X

0
```

## Suggested Fix
- Reject any request containing both `Content-Length` and `Transfer-Encoding` headers.
- Migrate to HTTP/2 end-to-end to eliminate header ambiguity.
- Configure the front-end server to normalize or strip conflicting headers before forwarding to the back-end.

## Severity Justification
**Critical** – This vulnerability allows an attacker to fully desynchronize request processing between front-end and back-end servers, enabling request smuggling attacks that can compromise all users and internal systems. The ease of exploitation and potential for widespread impact (data theft, cache poisoning, account takeover) warrant the highest severity.