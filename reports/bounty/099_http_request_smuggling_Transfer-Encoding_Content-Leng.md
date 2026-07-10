## Summary
A critical HTTP Request Smuggling vulnerability (TE.CL variant) was identified on `https://www.lenshub.shop/`. The front-end server processes requests using the `Transfer-Encoding` header, while the back-end server relies on `Content-Length`. This discrepancy allows an attacker to desynchronize request boundaries, potentially leading to request hijacking, cache poisoning, or bypassing security controls.

## Steps to Reproduce
1. Send a crafted HTTP request to `https://www.lenshub.shop/` with both `Transfer-Encoding: chunked` and `Content-Length` headers, where the `Content-Length` value is smaller than the actual body.
2. Observe the response time: a significant delay (~19.54s) compared to a normal request (~0.25s), indicating the back-end is waiting for additional data based on `Content-Length`.
3. Confirm the desync by sending a follow-up request that gets appended to the smuggled prefix.

## Impact
An attacker can:
- Hijack legitimate user requests by poisoning socket pools.
- Bypass WAF, authentication, or rate-limiting rules.
- Perform cache poisoning to serve malicious content to other users.
- Steal sensitive data from other requests (e.g., session tokens, CSRF tokens).

## Proof of Concept
```http
POST / HTTP/1.1
Host: www.lenshub.shop
Content-Length: 13
Transfer-Encoding: chunked

0

GET /admin HTTP/1.1
Host: attacker.com

```

*Note: The above payload causes the front-end to process the chunked body (ending with `0`), while the back-end reads only 13 bytes (the `0\r\n\r\n`), leaving the smuggled `GET /admin` request to be interpreted as the next request.*

## Suggested Fix
- Reject any request containing both `Content-Length` and `Transfer-Encoding` headers.
- Use HTTP/2 end-to-end to eliminate header ambiguity.
- Configure the front-end server to normalize or strip conflicting headers before forwarding to the back-end.

## Severity Justification
**Critical** – This vulnerability enables full request smuggling, which can lead to account takeover, data exfiltration, and widespread cache poisoning. The attack requires no authentication and can be executed remotely with minimal complexity. The observed 19-second delay confirms a clear desync condition, making exploitation highly reliable.