```markdown
## Summary
An HTTP Request Smuggling vulnerability (TE.TE desync) was identified at `https://www.lenshub.shop/products`. By obfuscating the `Transfer-Encoding` header (e.g., `Transfer-Encoding : chunked` with a trailing space), the front-end and back-end servers disagree on how to parse the request body. This allows an attacker to inject a smuggled request that will be processed by the back-end as a separate, unsanitized request.

## Steps to Reproduce
1. Send a crafted HTTP request to `https://www.lenshub.shop/products` with an obfuscated `Transfer-Encoding` header.
2. The front-end server interprets the header as `chunked` and processes the body accordingly.
3. The back-end server ignores the obfuscated header (or treats it as invalid) and processes the body as a normal `Content-Length` request.
4. This desynchronization allows the attacker to prepend a smuggled request that will be parsed by the back-end as a new request.

## Impact
- **Request hijacking**: An attacker can cause the back-end to process arbitrary requests, potentially bypassing authentication, WAF rules, or access controls.
- **Cache poisoning**: If a proxy or CDN is involved, the attacker can poison cached responses for other users.
- **Data leakage**: Sensitive data from other users’ requests may be reflected in smuggled responses.

## Proof of Concept (payload in code block)
```http
POST /products HTTP/1.1
Host: www.lenshub.shop
Content-Length: 44
Transfer-Encoding : chunked

0

GET /admin HTTP/1.1
Host: www.lenshub.shop
Foo: bar
```

## Suggested Fix
- **Strict header validation**: Reject any request with multiple `Transfer-Encoding` headers or malformed variants (e.g., trailing spaces, tabs, or extra colons).
- **Use HTTP/2**: HTTP/2 eliminates ambiguity by using a binary framing protocol, making smuggling attacks impossible.
- **Consistent parsing**: Ensure front-end and back-end servers use the same RFC-compliant parser for `Transfer-Encoding` and `Content-Length`.

## Severity Justification
**High** – This vulnerability enables request smuggling, which can lead to severe consequences such as session hijacking, cache poisoning, and bypassing security controls. The attack does not require authentication and can be executed with a single crafted request.
```