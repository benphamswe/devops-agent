```markdown
## Summary
A TE.TE HTTP Request Smuggling vulnerability was identified at `https://www.lenshub.shop/products/5`. By obfuscating the `Transfer-Encoding` header (e.g., appending a space before the colon), the front-end and back-end servers disagree on which header to process. This desync allows an attacker to poison the HTTP connection, potentially leading to request hijacking, cache poisoning, or bypassing security controls.

## Steps to Reproduce
1. Send a crafted HTTP request to `https://www.lenshub.shop/products/5` with an obfuscated `Transfer-Encoding` header.
2. Observe that the front-end server processes the legitimate `Content-Length` header, while the back-end interprets the obfuscated `Transfer-Encoding` as `chunked`.
3. The resulting desync causes the back-end to treat subsequent bytes as part of the next request, enabling smuggling.

## Impact
- **Request hijacking**: An attacker can prepend malicious requests to legitimate user traffic, stealing session tokens or credentials.
- **Cache poisoning**: Malicious responses can be cached and served to other users.
- **WAF bypass**: Smuggled requests may bypass security filters.
- **Data exposure**: Internal endpoints or sensitive data may be accessed.

## Proof of Concept (payload in code block)
```http
POST /products/5 HTTP/1.1
Host: www.lenshub.shop
Content-Length: 44
Transfer-Encoding : chunked

0

GET /admin HTTP/1.1
Host: internal.lenshub.shop
```

## Suggested Fix
- Strictly validate `Transfer-Encoding` headers: reject requests with multiple, malformed, or obfuscated values (e.g., extra spaces, tabs, or line feeds).
- Normalize headers before processing (e.g., strip whitespace around header names).
- Prefer HTTP/2 to eliminate header parsing ambiguities.
- Configure the front-end server to reject any request containing both `Content-Length` and `Transfer-Encoding`.

## Severity Justification
**High** – HTTP Request Smuggling can lead to severe security breaches, including session hijacking, cache poisoning, and bypassing access controls. The vulnerability is exploitable remotely without authentication, and the impact on confidentiality, integrity, and availability is significant.
```