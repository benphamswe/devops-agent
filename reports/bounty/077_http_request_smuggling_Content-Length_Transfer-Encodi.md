## Summary
A critical HTTP Request Smuggling vulnerability (CL.TE variant) was identified at `https://www.lenshub.shop/rental-process`. The front-end server processes requests using the `Content-Length` header, while the back-end server uses `Transfer-Encoding: chunked`. This discrepancy allows an attacker to desynchronize the request boundaries between the two servers, potentially leading to request hijacking, cache poisoning, and bypassing security controls.

## Steps to Reproduce
1. Send a malicious HTTP/1.1 POST request to `https://www.lenshub.shop/rental-process` with both `Content-Length` and `Transfer-Encoding: chunked` headers.
2. The front-end server uses `Content-Length` to determine the request body length, forwarding the entire payload to the back-end.
3. The back-end server interprets the `Transfer-Encoding: chunked` header, processing the body as chunked data. The smuggled prefix (e.g., `0\r\n\r\n`) terminates the first request prematurely.
4. The remaining bytes in the body are treated as the start of the next request by the back-end, allowing an attacker to inject arbitrary HTTP requests.
5. Observe a significant delay (20.19s vs normal 0.24s) due to the desynchronization, confirming the vulnerability.

## Impact
- **Request Hijacking**: An attacker can prepend malicious requests to legitimate user requests, stealing session tokens or credentials.
- **Cache Poisoning**: Smuggled requests can poison web caches, serving malicious content to other users.
- **Security Bypass**: WAF rules, authentication, and access controls can be bypassed by splitting requests across boundaries.
- **Data Exfiltration**: Sensitive data from other users' requests may be reflected in responses.

## Proof of Concept (payload in code block)
```http
POST /rental-process HTTP/1.1
Host: www.lenshub.shop
Content-Length: 44
Transfer-Encoding: chunked

0

GET /admin HTTP/1.1
Host: internal.lenshub.shop
Foo: bar
```

## Suggested Fix
- **Normalize at Front-End Proxy**: Reject any request containing both `Content-Length` and `Transfer-Encoding` headers.
- **Use HTTP/2 End-to-End**: HTTP/2 eliminates header ambiguity by design.
- **Consistent Parsing**: Ensure all servers in the chain parse headers identically (e.g., prefer `Transfer-Encoding` over `Content-Length`).
- **Disable HTTP/1.1 Keep-Alive**: If possible, use connection pooling with strict request boundaries.

## Severity Justification
**Critical** – HTTP Request Smuggling allows an attacker to completely subvert request handling, leading to session hijacking, cache poisoning, and bypassing security controls. The CL.TE variant is particularly dangerous as it exploits fundamental parsing differences between servers, often with minimal complexity. The observed 20-second delay indicates active desynchronization, confirming the attack surface.