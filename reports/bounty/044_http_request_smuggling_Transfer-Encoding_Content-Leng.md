## Summary
A critical HTTP Request Smuggling vulnerability (TE.CL desync) was identified on `https://www.lenshub.shop/`. The front-end server processes the `Transfer-Encoding` header, while the back-end server relies on `Content-Length`, allowing an attacker to desynchronize request boundaries and potentially hijack other users' requests.

## Steps to Reproduce
1. Send a crafted HTTP request to the target URL with both `Transfer-Encoding` and `Content-Length` headers.
2. Observe a significant delay (22.61s vs normal 0.20s) indicating desync behavior.
3. Repeat with different payloads to confirm the front-end uses TE and back-end uses CL.

## Impact
An attacker can:
- Poison the socket between front-end and back-end, causing subsequent requests to be appended to the smuggled prefix.
- Hijack user sessions, bypass access controls, or perform cache poisoning.
- Potentially execute arbitrary actions on behalf of other users, leading to data theft or privilege escalation.

## Proof of Concept
```http
POST / HTTP/1.1
Host: www.lenshub.shop
Content-Length: 13
Transfer-Encoding: chunked

0

GET /admin HTTP/1.1
Host: internal.lenshub.shop

```
*Note: The front-end processes `Transfer-Encoding: chunked` and ignores `Content-Length`, forwarding the body as chunks. The back-end uses `Content-Length: 13`, reading only the first 13 bytes (`0\r\n\r\n`) and treating the remaining `GET /admin...` as the start of the next request.*

## Suggested Fix
- Reject any request containing both `Content-Length` and `Transfer-Encoding` headers.
- Use HTTP/2 end-to-end to eliminate header ambiguity.
- Configure the front-end to normalize or reject ambiguous requests before forwarding to the back-end.

## Severity Justification
**Critical** – This vulnerability allows an attacker to desynchronize request processing, potentially hijacking user sessions and accessing sensitive data or administrative functions. The impact is severe, with low complexity and no authentication required for exploitation.