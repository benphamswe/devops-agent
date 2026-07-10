## Summary
A critical HTTP Request Smuggling vulnerability (CL.TE variant) was identified on `https://www.lenshub.shop/products/4`. The front-end server processes the `Content-Length` header, while the back-end server processes the `Transfer-Encoding: chunked` header. This desynchronization allows an attacker to inject a malicious request prefix that the back-end interprets as a new request, leading to request hijacking, cache poisoning, and security bypass.

## Steps to Reproduce
1. Send a crafted HTTP/1.1 POST request to `https://www.lenshub.shop/products/4` with both `Content-Length` and `Transfer-Encoding: chunked` headers.
2. The `Content-Length` header is set to a value that includes the smuggled request body (e.g., `Content-Length: 13`).
3. The `Transfer-Encoding: chunked` header is set to `chunked`, and the body is chunked-encoded with a final chunk size of `0`.
4. The front-end uses `Content-Length` to determine the request boundary, forwarding the entire payload to the back-end.
5. The back-end uses `Transfer-Encoding: chunked`, parsing the chunked body and treating the remaining bytes (after the chunked terminator) as the start of a new request.
6. Observe a significant delay (20.51s vs normal 0.70s) due to the back-end waiting for the smuggled request to complete.

## Impact
- **Request Hijacking**: An attacker can prepend a malicious request that the back-end processes as a separate request, potentially stealing session tokens or performing actions on behalf of other users.
- **Cache Poisoning**: Smuggled requests can poison the front-end cache, serving malicious content to subsequent users.
- **Security Bypass**: WAF, authentication, and access control checks applied by the front-end can be bypassed by smuggling requests directly to the back-end.
- **Data Exposure**: Sensitive data from other users' requests may be leaked if the smuggled request captures their input.

## Proof of Concept
```http
POST /products/4 HTTP/1.1
Host: www.lenshub.shop
Content-Type: application/x-www-form-urlencoded
Content-Length: 13
Transfer-Encoding: chunked

0

GET /admin HTTP/1.1
Host: www.lenshub.shop
```

## Suggested Fix
- **Normalize ambiguous requests**: Configure the front-end proxy to reject any request containing both `Content-Length` and `Transfer-Encoding` headers.
- **Use HTTP/2 end-to-end**: HTTP/2 eliminates the ambiguity of header-based request boundaries.
- **Ensure consistent parsing**: All servers in the chain (front-end, back-end, load balancers) must parse headers identically. Use a single, well-defined HTTP parser library.
- **Implement request validation**: Reject requests with malformed or conflicting headers at the earliest point in the chain.

## Severity Justification
**Critical** – This vulnerability allows an attacker to fully control the request flow between front-end and back-end servers, enabling request hijacking, cache poisoning, and bypass of security controls. The impact is systemic and can compromise the entire application and its users. The CVSS score is not provided due to the lack of a standard vector, but the risk is equivalent to a CVSS 9.0+ based on ease of exploitation and potential for widespread damage.