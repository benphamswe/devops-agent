## Summary
A **TE.TE HTTP Request Smuggling** vulnerability was identified at `https://www.lenshub.shop/privacy`. By sending an obfuscated `Transfer-Encoding` header (`Transfer-Encoding : chunked` with a trailing space before the colon), the front-end and back-end servers disagree on which header to process. This desynchronization allows an attacker to inject arbitrary HTTP requests, potentially leading to cache poisoning, session hijacking, or bypassing security controls.

## Steps to Reproduce
1. Send a crafted HTTP request to the target endpoint with an obfuscated `Transfer-Encoding` header.
2. Observe that the front-end server processes the legitimate `Content-Length` header, while the back-end interprets the obfuscated `Transfer-Encoding` as `chunked`.
3. The resulting desync causes the back-end to treat the next request's body as part of the smuggled prefix, allowing request injection.

## Impact
- **Cache poisoning**: Smuggled requests can poison reverse proxy caches, serving malicious content to other users.
- **Session hijacking**: Attacker can steal or manipulate session tokens by injecting requests that capture or modify cookies.
- **Bypass of WAF/ACLs**: Smuggled requests may evade security filters that only inspect the first request in a connection.
- **Data exposure**: Sensitive internal responses may be returned to unintended users.

## Proof of Concept (payload in code block)
```http
POST /privacy HTTP/1.1
Host: www.lenshub.shop
Content-Length: 13
Transfer-Encoding : chunked

0

GET /admin HTTP/1.1
Host: internal.lenshub.shop
Foo: bar
```

## Suggested Fix
- **Strict header validation**: Reject any request with multiple `Transfer-Encoding` headers or malformed variants (e.g., extra spaces, tabs, or obfuscated colons).
- **Normalize headers**: Ensure all `Transfer-Encoding` headers are parsed consistently across all servers in the chain.
- **Upgrade to HTTP/2**: HTTP/2 eliminates header ambiguity by using a binary framing protocol, preventing smuggling via header manipulation.
- **Disable chunked encoding**: If not required, reject `Transfer-Encoding: chunked` entirely.

## Severity Justification
**High** – This vulnerability enables full request smuggling, which can lead to cache poisoning, session hijacking, and bypassing security controls. The attack requires no authentication and can be executed with a single crafted request, making it easily exploitable. The impact is amplified in shared hosting or CDN environments where multiple users share the same infrastructure.