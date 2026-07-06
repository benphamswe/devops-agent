```markdown
## Summary
A **TE.TE HTTP Request Smuggling** vulnerability was identified at `https://www.lenshub.shop/products/2`. By obfuscating the `Transfer-Encoding` header (e.g., appending a space before the colon), the front-end and back-end servers disagree on which header to process. This desynchronization allows an attacker to inject arbitrary HTTP requests, potentially leading to cache poisoning, session hijacking, or bypassing security controls.

## Steps to Reproduce
1. Send a crafted HTTP request to the target endpoint with an obfuscated `Transfer-Encoding` header.
2. Observe that the front-end server interprets the obfuscated header as a valid `Transfer-Encoding: chunked`, while the back-end ignores it (or vice versa).
3. Inject a malicious request body that will be interpreted as a separate HTTP request by the back-end server.
4. Confirm desync by sending a follow-up request and observing unexpected behavior (e.g., response mismatch, delayed responses, or error messages).

## Impact
- **Cache Poisoning:** Attacker can poison web caches to serve malicious content to other users.
- **Session Hijacking:** By smuggling requests, an attacker can steal or manipulate user sessions.
- **Security Bypass:** WAF or authentication checks can be bypassed by splitting requests across the front-end/back-end boundary.
- **Data Leakage:** Sensitive data from other users’ requests may be exposed in error responses or logs.

## Proof of Concept (payload in code block)
```http
POST /products/2 HTTP/1.1
Host: www.lenshub.shop
Content-Type: application/x-www-form-urlencoded
Content-Length: 4
Transfer-Encoding : chunked

65
GET /admin HTTP/1.1
Host: internal.lenshub.shop
Foo: bar
0

```
*Note: The obfuscated header `Transfer-Encoding : chunked` (space before colon) causes the front-end to treat it as `Transfer-Encoding: chunked`, while the back-end may ignore it due to the malformed name.*

## Suggested Fix
- **Strict Header Validation:** Reject any request with multiple or malformed `Transfer-Encoding` headers (e.g., extra spaces, tabs, or unusual casing).
- **Use HTTP/2:** HTTP/2 eliminates header parsing ambiguities by design.
- **Consistent Server Configuration:** Ensure front-end and back-end servers use identical header parsing logic (e.g., both ignore obfuscated headers or both reject them).
- **Disable Chunked Encoding:** If not required, disable `Transfer-Encoding: chunked` on the back-end.

## Severity Justification
**High** – HTTP Request Smuggling can lead to severe security breaches, including cache poisoning, session hijacking, and bypassing access controls. The attack is relatively easy to execute and can affect multiple users simultaneously. Although no CVSS score is provided, the impact aligns with a CVSS v3.1 score of 7.5–8.5 (High) based on network exploitability and potential for data compromise.
```