```markdown
## Summary
A TE.TE HTTP Request Smuggling vulnerability was identified at `https://www.lenshub.shop/products/5`. By obfuscating the `Transfer-Encoding` header (e.g., appending a space before the colon), the front-end and back-end servers disagree on which header to process. This desynchronization allows an attacker to inject arbitrary HTTP requests, potentially leading to cache poisoning, session hijacking, or bypassing security controls.

## Steps to Reproduce
1. Send a crafted HTTP request to the target URL with an obfuscated `Transfer-Encoding` header.
2. Observe that the front-end server processes the obfuscated header as valid, while the back-end interprets the legitimate `Transfer-Encoding: chunked` header.
3. The desync causes the back-end to treat subsequent bytes as a new request, enabling smuggling.

## Impact
- **Cache poisoning**: Inject responses that poison the cache for other users.
- **Session hijacking**: Steal cookies or tokens from other users' requests.
- **Bypass WAF/ACLs**: Smuggle requests that bypass front-end security checks.
- **Data exfiltration**: Access internal endpoints or sensitive data.

## Proof of Concept
```http
POST /products/5 HTTP/1.1
Host: www.lenshub.shop
Content-Type: application/x-www-form-urlencoded
Content-Length: 4
Transfer-Encoding : chunked

1a
GET /admin HTTP/1.1
Host: internal.lenshub.shop
X-Ignore: X
```

## Suggested Fix
- Strictly validate `Transfer-Encoding` headers: reject requests with multiple or malformed values (e.g., extra spaces, tabs).
- Normalize headers before processing (e.g., strip whitespace around header names).
- Use HTTP/2 to eliminate header parsing ambiguities.
- Implement request boundary enforcement (e.g., drop connections on desync detection).

## Severity Justification
**High** – The vulnerability enables request smuggling, which can lead to cache poisoning, session hijacking, and bypassing security controls. Exploitation requires no authentication and can impact multiple users.
```