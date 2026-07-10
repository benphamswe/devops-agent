```markdown
## Summary
A TE.TE HTTP Request Smuggling vulnerability was identified at `https://www.lenshub.shop/products/3`. By obfuscating the `Transfer-Encoding` header (e.g., appending a space before the colon), the front-end and back-end servers disagree on which header to process. This desynchronization allows an attacker to poison the socket, potentially leading to request hijacking, cache poisoning, or bypassing security controls.

## Steps to Reproduce
1. Send a crafted HTTP request to the target URL with an obfuscated `Transfer-Encoding` header.
2. Observe that the front-end server processes the legitimate `Content-Length` header, while the back-end interprets the obfuscated `Transfer-Encoding` as `chunked`.
3. This discrepancy causes the back-end to treat the next request's body as part of the current request, resulting in a desync.

## Impact
- **Request Hijacking**: An attacker can prepend malicious content to subsequent legitimate requests, stealing session tokens or credentials.
- **Cache Poisoning**: Poisoned responses can be cached and served to other users, leading to widespread data exposure or defacement.
- **Bypassing WAFs/Access Controls**: Smuggled requests may evade security filters by appearing as a single valid request to the front-end.

## Proof of Concept
```http
POST /products/3 HTTP/1.1
Host: www.lenshub.shop
Content-Length: 6
Transfer-Encoding : chunked

0

G
```
*Note: The space before the colon in `Transfer-Encoding : chunked` causes the front-end to ignore it (falling back to `Content-Length`), while the back-end processes it as chunked encoding, desynchronizing the connection.*

## Suggested Fix
- **Strict Header Validation**: Reject any request with multiple or malformed `Transfer-Encoding` headers (e.g., extra spaces, tabs, or obfuscated characters).
- **Use HTTP/2**: HTTP/2 eliminates header parsing ambiguities by design, preventing smuggling attacks.
- **Consistent Server Configuration**: Ensure all intermediary servers (reverse proxies, load balancers) agree on header precedence and parsing rules.

## Severity Justification
**High** – This vulnerability enables an attacker to poison HTTP connections, potentially compromising multiple users' sessions and cached data. The impact is amplified in shared hosting or CDN environments where cache poisoning can affect a large user base. Although no CVSS score is provided, the ease of exploitation and severe consequences (e.g., session hijacking, data theft) warrant a high severity rating.
```