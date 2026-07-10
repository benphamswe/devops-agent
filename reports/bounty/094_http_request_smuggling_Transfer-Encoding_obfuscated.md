```markdown
## Summary
A TE.TE HTTP Request Smuggling vulnerability was identified on `https://www.lenshub.shop/products/2`. By obfuscating the `Transfer-Encoding` header (e.g., adding a trailing space), the front-end and back-end servers disagree on which header to process, enabling request smuggling. This can lead to cache poisoning, session hijacking, or bypassing security controls.

## Steps to Reproduce
1. Send a crafted HTTP request to `https://www.lenshub.shop/products/2` with an obfuscated `Transfer-Encoding` header.
2. Observe that the front-end server processes the obfuscated header as `Transfer-Encoding: chunked`, while the back-end ignores it or treats it as invalid.
3. Inject a smuggled request prefix within the body of the initial request.
4. Confirm desync by sending a follow-up request that triggers the smuggled content (e.g., reflected in response or causing a timeout).

## Impact
- **Cache poisoning**: Attacker can poison reverse proxy caches to serve malicious content to other users.
- **Session hijacking**: Smuggled requests can steal or manipulate session tokens.
- **Security bypass**: WAF rules or access controls can be circumvented by splitting requests across boundaries.

## Proof of Concept (payload in code block)
```http
POST /products/2 HTTP/1.1
Host: www.lenshub.shop
Content-Type: application/x-www-form-urlencoded
Content-Length: 4
Transfer-Encoding : chunked

65
GET /admin HTTP/1.1
Host: internal
X-Ignore: X
0

```
*Note: The obfuscated `Transfer-Encoding : chunked` (space before colon) causes the front-end to treat it as valid, while the back-end ignores it, processing the `Content-Length` header instead. The smuggled `GET /admin` request is then parsed by the back-end.*

## Suggested Fix
- **Strict header validation**: Reject any request with multiple or malformed `Transfer-Encoding` headers (e.g., extra spaces, tabs, or line breaks).
- **Use HTTP/2**: HTTP/2 eliminates header parsing ambiguities by design.
- **Consistent server configuration**: Ensure front-end and back-end servers use the same header parsing logic (e.g., both reject obfuscated headers).

## Severity Justification
**High** – This vulnerability allows an attacker to desynchronize the front-end and back-end servers, leading to cache poisoning, session hijacking, and potential access to internal endpoints. The attack is straightforward to execute and does not require authentication.
```