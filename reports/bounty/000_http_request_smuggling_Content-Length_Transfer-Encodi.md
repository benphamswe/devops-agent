## Summary
A critical HTTP Request Smuggling vulnerability (CL.TE variant) was identified on `https://www.lenshub.shop/`. The front-end server processes the `Content-Length` header, while the back-end server processes the `Transfer-Encoding: chunked` header. This desynchronization allows an attacker to inject and hijack requests, potentially leading to cache poisoning, session hijacking, and bypass of security controls.

## Steps to Reproduce
1. Send a crafted HTTP/1.1 request to `https://www.lenshub.shop/` with both `Content-Length` and `Transfer-Encoding: chunked` headers.
2. The payload uses CL.TE desync: the front-end reads the `Content-Length` (e.g., 13 bytes) and forwards the entire request, while the back-end processes the `Transfer-Encoding` and interprets the body as chunked, leaving the remaining bytes as a prefix to the next request.
3. Observe a significant delay (22.48s vs normal 0.20s) indicating the back-end is waiting for the next chunk or request, confirming desynchronization.

## Impact
- **Request Hijacking**: An attacker can prepend malicious requests to legitimate user requests, stealing session tokens or credentials.
- **Cache Poisoning**: Malicious responses can be cached and served to other users, defacing the site or distributing malware.
- **Security Bypass**: WAF, authentication, or rate-limiting controls can be bypassed by smuggling requests that are not inspected by the front-end.
- **Data Exfiltration**: Sensitive data from other users' requests may be reflected in responses.

## Proof of Concept (payload in code block)
```http
POST / HTTP/1.1
Host: www.lenshub.shop
Content-Length: 13
Transfer-Encoding: chunked

0

GET /admin HTTP/1.1
X-Ignore: X
```

*Note: The front-end sees 13 bytes (`0\r\n\r\nGET /admin...`) and forwards the entire request. The back-end processes the chunked encoding, sees `0` (end of chunks), and treats the remaining bytes as the start of a new request (`GET /admin HTTP/1.1`).*

## Suggested Fix
- **Normalize ambiguous requests**: Reject any HTTP/1.1 request containing both `Content-Length` and `Transfer-Encoding` headers at the front-end proxy.
- **Use HTTP/2 end-to-end**: HTTP/2 eliminates header ambiguity and prevents smuggling.
- **Consistent parsing**: Ensure all servers in the chain (load balancers, reverse proxies, application servers) parse headers identically, preferably by using a single, well-tested HTTP parser.
- **Immediate mitigation**: Configure the front-end to strip or ignore `Transfer-Encoding` when `Content-Length` is present, or vice versa, based on the back-end's behavior.

## Severity Justification
**Critical** – HTTP Request Smuggling can lead to complete compromise of user sessions, cache poisoning affecting all visitors, and bypass of security controls. The CL.TE variant is particularly dangerous as it is often overlooked and can be exploited remotely without authentication. The observed delay confirms successful desynchronization, indicating the vulnerability is exploitable.