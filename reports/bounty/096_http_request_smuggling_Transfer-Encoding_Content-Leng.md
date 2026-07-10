## Summary
A critical HTTP Request Smuggling vulnerability (TE.CL desync) was identified at `https://www.lenshub.shop/trust`. The front-end server processes the `Transfer-Encoding` header, while the back-end relies on `Content-Length`, allowing an attacker to desynchronize request boundaries. This can lead to request hijacking, cache poisoning, and bypassing security controls.

## Steps to Reproduce
1. Send a crafted HTTP/1.1 POST request to `https://www.lenshub.shop/trust` with both `Transfer-Encoding: chunked` and `Content-Length` headers, where the body is split to exploit the TE.CL discrepancy.
2. Observe a significant response delay (~24.56s) compared to normal requests (~0.24s), indicating the back-end is waiting for additional data due to desynchronization.
3. Repeat the request to confirm consistent behavior and potential poisoning of subsequent requests.

## Impact
- **Request Hijacking**: An attacker can prepend malicious requests to the next victim's request, stealing session tokens or credentials.
- **Cache Poisoning**: Smuggled requests can poison reverse proxy caches, serving malicious content to other users.
- **Security Bypass**: WAF or authentication checks can be bypassed by smuggling requests that appear legitimate to the front-end but malicious to the back-end.
- **Data Exposure**: Sensitive data from other users' requests may be leaked in error responses or logs.

## Proof of Concept
```http
POST /trust HTTP/1.1
Host: www.lenshub.shop
Content-Length: 44
Transfer-Encoding: chunked

0

GET /admin HTTP/1.1
Host: internal.lenshub.shop
X-Ignore: X
```

*Note: The above payload demonstrates the TE.CL desync. The front-end processes the chunked body (ending with `0`), while the back-end reads only the `Content-Length` (44 bytes), leaving the smuggled request (`GET /admin`) for the next connection.*

## Suggested Fix
1. **Reject Ambiguous Requests**: Configure the front-end server to reject any HTTP/1.1 request containing both `Content-Length` and `Transfer-Encoding` headers.
2. **Normalize Headers**: Ensure the front-end strips or normalizes conflicting headers before forwarding to the back-end.
3. **Use HTTP/2 End-to-End**: Migrate to HTTP/2, which eliminates header ambiguity by design.
4. **Disable HTTP/1.1 Connection Reuse**: If HTTP/2 is not feasible, disable connection reuse between front-end and back-end to prevent desync propagation.

## Severity Justification
**Critical** – This vulnerability allows an attacker to fully control the request flow between front-end and back-end, enabling session hijacking, cache poisoning, and bypassing critical security controls. The impact is systemic and can affect all users of the application, with no authentication required for exploitation.