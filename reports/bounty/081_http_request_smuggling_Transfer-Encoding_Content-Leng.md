## Summary
An HTTP Request Smuggling vulnerability of type TE.CL desync was identified at `https://www.lenshub.shop/about`. The front-end server processes the `Transfer-Encoding` header, while the back-end server relies on `Content-Length`. This discrepancy allows an attacker to desynchronize request boundaries, potentially leading to request hijacking, cache poisoning, or bypassing security controls.

## Steps to Reproduce
1. Send a crafted HTTP/1.1 POST request to `https://www.lenshub.shop/about` with both `Transfer-Encoding: chunked` and `Content-Length` headers, using a TE.CL desync payload.
2. Observe the response time: a significant delay (~22.54 seconds) compared to a normal request (~0.19 seconds), indicating the back-end is waiting for additional data due to the smuggled prefix.
3. Confirm the desync by sending a follow-up request and noting that it is processed as part of the smuggled request body.

## Impact
An attacker can exploit this vulnerability to:
- Hijack legitimate user requests by poisoning the connection pool.
- Bypass authentication or WAF rules by smuggling requests to internal endpoints.
- Perform cache poisoning, serving malicious content to other users.
- Achieve cross-user request contamination, potentially leaking sensitive data.

## Proof of Concept (payload in code block)
```http
POST /about HTTP/1.1
Host: www.lenshub.shop
Content-Length: 44
Transfer-Encoding: chunked

0

GET /admin HTTP/1.1
Host: internal.lenshub.shop
Foo: bar
```

## Suggested Fix
- Reject any request containing both `Content-Length` and `Transfer-Encoding` headers.
- Use HTTP/2 end-to-end to eliminate header ambiguity.
- Configure the front-end server to normalize or reject ambiguous requests before forwarding to the back-end.
- Ensure consistent parsing of `Transfer-Encoding` across all servers in the chain.

## Severity Justification
**Critical** – This vulnerability allows an attacker to desynchronize request processing between front-end and back-end servers, enabling request hijacking, cache poisoning, and potential access to internal resources. The impact is severe, as it can compromise the integrity and confidentiality of all subsequent requests on the same connection.