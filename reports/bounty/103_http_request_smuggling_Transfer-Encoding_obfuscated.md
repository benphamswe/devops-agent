```markdown
## Summary
A TE.TE HTTP Request Smuggling vulnerability was identified at `https://www.lenshub.shop/products/1`. By obfuscating the `Transfer-Encoding` header (e.g., appending a trailing space), the front-end and back-end servers parse the header differently, allowing an attacker to desynchronize the request stream and potentially poison caches, bypass security controls, or hijack user sessions.

## Steps to Reproduce
1. Send a crafted HTTP request to the target URL with an obfuscated `Transfer-Encoding` header.
2. Observe that the front-end server processes the obfuscated header as a valid `Transfer-Encoding: chunked`, while the back-end server ignores it (or treats it as a separate header).
3. Inject a smuggled request prefix within the body of the initial request.
4. Verify desynchronization by sending a follow-up request and observing that it is appended to the smuggled prefix (e.g., reflected in response time or content).

## Impact
- **Cache poisoning**: Attacker can poison reverse proxy caches to serve malicious content to other users.
- **Session hijacking**: Smuggled requests can steal or manipulate session tokens.
- **Bypass of security controls**: WAFs or access controls may be evaded by splitting the request across multiple packets.
- **Privilege escalation**: Smuggled requests can impersonate other users or access restricted endpoints.

## Proof of Concept (payload in code block)
```http
POST /products/1 HTTP/1.1
Host: www.lenshub.shop
Content-Length: 44
Transfer-Encoding : chunked

0

GET /admin HTTP/1.1
Host: internal.lenshub.shop
Foo: bar
```

*Note: The obfuscated `Transfer-Encoding : chunked` (with a trailing space before the colon) causes the front-end to interpret it as `Transfer-Encoding: chunked`, while the back-end sees a malformed header and falls back to `Content-Length`, enabling the desync.*

## Suggested Fix
- **Strict header validation**: Reject any request with multiple `Transfer-Encoding` headers or malformed variations (e.g., trailing spaces, tabs, or line feeds).
- **Use HTTP/2**: HTTP/2 eliminates header parsing ambiguities by using a binary framing protocol.
- **Consistent parsing**: Ensure front-end and back-end servers use the same HTTP parser library and configuration.
- **Disable chunked transfer encoding**: If not required, disable `Transfer-Encoding: chunked` on the back-end.

## Severity Justification
**High** – The vulnerability allows an attacker to desynchronize the HTTP request stream, leading to cache poisoning, session hijacking, and bypass of security controls. Exploitation requires no authentication and can be executed remotely with minimal complexity. The impact is broad, affecting all users behind the vulnerable proxy.
```