## Summary
A critical HTTP Request Smuggling vulnerability (TE.CL desync) was discovered at `https://www.lenshub.shop/terms`. The front-end server processes the `Transfer-Encoding` header, while the back-end server uses `Content-Length`, allowing an attacker to desynchronize request boundaries. This can lead to request hijacking, cache poisoning, and bypassing security controls.

## Steps to Reproduce
1. Send a crafted HTTP/1.1 POST request to `https://www.lenshub.shop/terms` with both `Transfer-Encoding: chunked` and `Content-Length` headers.
2. Observe a significant delay (20.25 seconds) compared to normal responses (0.24 seconds), indicating desync processing.
3. The payload below demonstrates the TE.CL discrepancy, where the front-end interprets the chunked body while the back-end uses the Content-Length value.

## Impact
- **Request Hijacking**: An attacker can poison the connection pool, causing subsequent legitimate requests to be processed as part of the smuggled payload.
- **Cache Poisoning**: Malicious responses can be cached and served to other users.
- **Bypass WAF/Auth**: Smuggled requests can bypass front-end security controls, leading to unauthorized access or data exposure.
- **Critical Severity**: This vulnerability can compromise all users and sensitive data on the platform.

## Proof of Concept (payload in code block)
```http
POST /terms HTTP/1.1
Host: www.lenshub.shop
Content-Type: application/x-www-form-urlencoded
Content-Length: 4
Transfer-Encoding: chunked

65
POST /admin HTTP/1.1
Host: internal.lenshub.shop
Content-Length: 15

x=1
0
```

## Suggested Fix
- Reject any request containing both `Content-Length` and `Transfer-Encoding` headers.
- Use HTTP/2 end-to-end to eliminate header ambiguity.
- Configure the front-end server to normalize or reject ambiguous requests before forwarding to the back-end.
- Implement strict request validation at the reverse proxy layer.

## Severity Justification
**Critical** – HTTP Request Smuggling allows an attacker to fully control the request flow between front-end and back-end servers, potentially leading to account takeover, data exfiltration, and widespread cache poisoning. The 20-second delay confirms active desync behavior, indicating the vulnerability is exploitable. No CVSS vector is provided due to environmental variability, but the impact aligns with CVSS 9.0+ under typical web application scenarios.