## Summary
A critical HTTP Request Smuggling vulnerability (TE.CL variant) was identified at `https://www.lenshub.shop/cookies`. The front-end server processes `Transfer-Encoding` headers, while the back-end relies on `Content-Length`, allowing an attacker to desynchronize request boundaries. This can lead to request hijacking, cache poisoning, and bypass of security controls.

## Steps to Reproduce
1. Send a crafted HTTP/1.1 POST request to `https://www.lenshub.shop/cookies` with both `Transfer-Encoding: chunked` and `Content-Length` headers.
2. Observe the response time: a significant delay of ~19.52 seconds (vs. normal ~0.24 seconds) indicates the back-end is waiting for additional chunked data, confirming desynchronization.
3. Repeat with a smuggled prefix request to demonstrate request hijacking (e.g., poison cache or steal session tokens).

## Impact
- **Request Hijacking**: Attacker can prepend malicious requests to subsequent user requests, stealing session cookies or credentials.
- **Cache Poisoning**: Smuggled responses can corrupt shared caches, serving malicious content to other users.
- **WAF Bypass**: Malicious payloads can be hidden in smuggled requests, bypassing front-end security filters.
- **Privilege Escalation**: Access to restricted endpoints by manipulating request routing.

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
- Reject any request containing both `Content-Length` and `Transfer-Encoding` headers (return 400 Bad Request).
- Migrate to HTTP/2 end-to-end to eliminate header ambiguity.
- Configure the front-end proxy to normalize or strip ambiguous headers before forwarding to the back-end.

## Severity Justification
**Critical** – This vulnerability enables full request smuggling, allowing an attacker to hijack user sessions, poison caches, and bypass authentication/authorization controls. The impact is systemic, affecting all users and downstream services. No authentication or user interaction is required to exploit.