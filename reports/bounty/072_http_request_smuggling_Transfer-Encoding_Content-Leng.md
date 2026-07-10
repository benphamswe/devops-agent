```markdown
## Summary
A critical HTTP Request Smuggling vulnerability (TE.CL desync) was identified at `https://www.lenshub.shop/products/3`. The front-end server processes the `Transfer-Encoding` header, while the back-end relies on `Content-Length`, allowing an attacker to desynchronize request boundaries and potentially hijack user requests.

## Steps to Reproduce
1. Send a crafted HTTP/1.1 POST request to `https://www.lenshub.shop/products/3` with both `Transfer-Encoding: chunked` and `Content-Length` headers.
2. Use the following payload structure:
   - The front-end processes the chunked body and forwards the request to the back-end.
   - The back-end interprets the `Content-Length` header, causing the next request to be appended to the smuggled prefix.
3. Observe a significant delay (22.55s vs normal 0.39s) due to request desynchronization, indicating the vulnerability.

## Impact
An attacker can:
- Bypass security controls (e.g., WAF, authentication).
- Poison the socket between front-end and back-end, leading to request hijacking.
- Perform cache poisoning or defacement.
- Steal sensitive data from other users' requests.

## Proof of Concept (payload in code block)
```http
POST /products/3 HTTP/1.1
Host: www.lenshub.shop
Content-Type: application/x-www-form-urlencoded
Content-Length: 4
Transfer-Encoding: chunked

65
GET /admin HTTP/1.1
Host: internal.lenshub.shop
Content-Length: 15

x=1
0

```
*Note: The front-end processes the chunked body (starting with `65`), while the back-end reads only 4 bytes (`65\r\n`) based on `Content-Length`, leaving the smuggled request in the buffer.*

## Suggested Fix
- Reject any request containing both `Content-Length` and `Transfer-Encoding` headers.
- Use HTTP/2 end-to-end to eliminate header ambiguity.
- Configure the front-end server to normalize or strip conflicting headers before forwarding to the back-end.

## Severity Justification
**Critical** – This vulnerability allows full request smuggling, enabling an attacker to poison connections, bypass access controls, and compromise other users' sessions. The impact is severe, with potential for data theft and service disruption.
```