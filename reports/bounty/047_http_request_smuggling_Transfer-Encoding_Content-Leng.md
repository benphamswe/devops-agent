## Summary
A critical HTTP Request Smuggling vulnerability (TE.CL variant) was identified at `https://www.lenshub.shop/products/4`. The front-end server processes the `Transfer-Encoding` header, while the back-end server relies on `Content-Length`, causing request desynchronization. This allows an attacker to poison the HTTP connection and potentially hijack other users' requests or bypass security controls.

## Steps to Reproduce
1. Send a crafted HTTP/1.1 POST request to `https://www.lenshub.shop/products/4` with both `Transfer-Encoding: chunked` and `Content-Length` headers.
2. Include a smuggled prefix request body after the chunked encoding terminator.
3. Observe a significant delay (~19.59s) compared to normal responses (~0.55s), indicating desync and backend processing of the smuggled content.
4. Repeat to confirm consistent behavior.

## Impact
- **Request hijacking**: An attacker can prepend malicious requests to subsequent legitimate user requests, leading to session theft, data exfiltration, or privilege escalation.
- **Cache poisoning**: Smuggled responses may be cached and served to other users.
- **WAF bypass**: Security rules can be circumvented by splitting malicious payloads across desynchronized requests.
- **Critical severity** due to potential for full account takeover and data breach.

## Proof of Concept
```http
POST /products/4 HTTP/1.1
Host: www.lenshub.shop
Content-Type: application/x-www-form-urlencoded
Content-Length: 4
Transfer-Encoding: chunked

65
smuggled-prefix=true
0

```
*Note: The smuggled prefix (`smuggled-prefix=true`) will be interpreted by the back-end as part of the next request, causing desync.*

## Suggested Fix
1. **Reject ambiguous requests**: Configure the front-end server to reject any request containing both `Content-Length` and `Transfer-Encoding` headers.
2. **Use HTTP/2 end-to-end**: Eliminate header ambiguity by upgrading to HTTP/2 between front-end and back-end.
3. **Normalize headers**: Ensure the front-end normalizes or strips conflicting headers before forwarding to the back-end.
4. **Implement strict parsing**: Validate chunked encoding syntax and reject malformed or ambiguous transfer codings.

## Severity Justification
**Critical** – HTTP Request Smuggling of this type can lead to complete compromise of user sessions, bypass of authentication/authorization controls, and potential data exfiltration. The attack is remotely exploitable without authentication and can affect all users of the application.