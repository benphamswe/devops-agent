## Summary
An HTTP Request Smuggling vulnerability of type TE.CL (Transfer-Encoding / Content-Length desync) was identified at `https://www.lenshub.shop/products/1`. The front-end server processes the `Transfer-Encoding` header, while the back-end server relies on `Content-Length`, allowing an attacker to desynchronize request boundaries and potentially hijack other users' requests or poison caches.

## Steps to Reproduce
1. Send a crafted HTTP/1.1 POST request to `https://www.lenshub.shop/products/1` with both `Transfer-Encoding: chunked` and `Content-Length` headers, where the smuggled prefix is defined in the chunk body.
2. Observe a significant delay (~19.54s) compared to normal requests (~0.52s), indicating the back-end is waiting for additional data based on `Content-Length` while the front-end has already forwarded the chunked body.
3. Repeat with a normal request to confirm baseline timing.

## Impact
- **Request hijacking**: An attacker can prepend a malicious request to a victim's request, causing the back-end to process attacker-controlled data as part of the victim's session.
- **Cache poisoning**: Smuggled requests can be stored in intermediate caches, serving malicious content to subsequent users.
- **Session theft**: By desynchronizing the connection, an attacker can steal authentication tokens or perform actions on behalf of other users.

## Proof of Concept
```http
POST /products/1 HTTP/1.1
Host: www.lenshub.shop
Content-Type: application/x-www-form-urlencoded
Content-Length: 44
Transfer-Encoding: chunked

0

GET /admin HTTP/1.1
X-Ignore: X
```

*Note: The smuggled prefix (`GET /admin`) will be processed by the back-end as the start of the next request, while the front-end treats the current request as complete after the `0` chunk.*

## Suggested Fix
- Reject any request containing both `Content-Length` and `Transfer-Encoding` headers.
- Use HTTP/2 end-to-end to eliminate header ambiguity.
- Configure the front-end server to normalize or strip conflicting headers before forwarding to the back-end.

## Severity Justification
**Critical** – HTTP Request Smuggling allows an attacker to bypass security controls, intercept sensitive data, and poison caches, potentially affecting all users of the application. The TE.CL variant is particularly dangerous as it exploits fundamental parsing differences between front-end and back-end servers, often with minimal prerequisites.