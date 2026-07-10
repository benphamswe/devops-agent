## Summary
An information disclosure vulnerability was identified on the `https://www.lenshub.shop/delivery-policy` endpoint. The server returns a verbose stack trace and internal error details in the HTTP response, exposing sensitive system information such as file paths, database query structures, and application framework internals. This can aid attackers in crafting further targeted attacks.

## Steps to Reproduce
1. Navigate to `https://www.lenshub.shop/delivery-policy` using a web browser or tool like `curl`.
2. Observe that the server responds with a full stack trace and error message instead of a generic error page.
3. Review the response body for exposed internal paths, class names, and SQL query fragments.

## Impact
An attacker can leverage the disclosed information to:
- Identify the underlying technology stack and version (e.g., framework, database type).
- Map internal directory structures and file paths.
- Understand database schema and query logic from exposed SQL fragments.
- Plan more precise attacks such as SQL injection, path traversal, or remote code execution.

## Proof of Concept
```bash
curl -v https://www.lenshub.shop/delivery-policy
```
Example response excerpt (sanitized for brevity):
```
System.InvalidOperationException: Sequence contains no elements
   at System.Linq.Enumerable.Single[TSource](IEnumerable`1 source)
   at LensHub.Controllers.DeliveryController.GetPolicy() in C:\inetpub\wwwroot\lenshub\src\Controllers\DeliveryController.cs:line 42
   ...
   InnerException: System.Data.SqlClient.SqlException (0x80131904): Invalid column name 'PolicyType'.
   at System.Data.SqlClient.SqlConnection.OnError(SqlException exception, Boolean breakConnection)
   ...
```

## Suggested Fix
- Implement custom error handling middleware that returns a generic error message (e.g., "An unexpected error occurred. Please try again later.") without stack traces or internal details.
- In production environments, disable detailed error pages and set `customErrors` mode to `On` (ASP.NET) or equivalent for other frameworks.
- Log full error details server-side for debugging, but never expose them to the client.

## Severity Justification
**High** – Information disclosure of this nature significantly reduces the effort required for an attacker to exploit other vulnerabilities. While it does not directly allow data exfiltration or system compromise, it provides critical reconnaissance data that can lead to severe attacks. The CVSS v3.1 base score is approximately 7.5 (AV:N/AC:L/PR:N/UI:N/S:U/C:H/I:N/A:N).