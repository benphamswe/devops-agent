## Summary
An HTTP Request Smuggling vulnerability (TE.TE desync) was identified at `https://www.lenshub.shop/about`. By obfuscating the `Transfer-Encoding` header (e.g., appending a space before the colon), the front-end and back-end servers disagree on which header to process. This allows an attacker to desynchronize the request boundaries, potentially leading to request smuggling, cache poisoning, or session hijacking.

## Steps to Reproduce
1. Send a crafted HTTP/1.1 request to `https://www.lenshub.shop/about` with an obfuscated `Transfer-Encoding` header.
2. Observe that the front-end server interprets the obfuscated header as a valid `Transfer-Encoding: chunked`, while the back-end ignores it or treats it as a separate header.
3. The resulting desync causes the back-end to interpret the next request's body as part of the smuggled payload.
4. Repeat the request to confirm consistent desync behavior.

## Impact
- **Request Smuggling**: An attacker can prepend malicious requests to the next legitimate user's request, potentially stealing session tokens, performing cache poisoning, or bypassing security controls.
- **Cache Poisoning**: Smuggled responses can poison the cache, serving malicious content to other users.
- **Session Hijacking**: By smuggling a request that captures another user's session, an attacker can impersonate authenticated users.

## Proof of Concept (payload in code block)
```http
POST /about HTTP/1.1
Host: www.lenshub.shop
Content-Length: 13
Transfer-Encoding : chunked

0

GET /admin HTTP/1.1
Host: www.lenshub.shop

```

## Suggested Fix
- Strictly validate `Transfer-Encoding` headers: reject any request with multiple or malformed `Transfer-Encoding` values (e.g., spaces, tabs, or extra characters).
- Normalize header parsing across all servers (front-end and back-end) to use the same interpretation rules.
- Migrate to HTTP/2 to eliminate header parsing ambiguities inherent in HTTP/1.1.

## Severity Justification
**High** – HTTP Request Smuggling can lead to severe security breaches, including cache poisoning, session hijacking, and bypassing WAF or authentication controls. The vulnerability is exploitable remotely without authentication, and the impact on confidentiality, integrity, and availability is significant.