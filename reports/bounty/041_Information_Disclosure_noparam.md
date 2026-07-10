## Summary
An information disclosure vulnerability was identified on the `lenshub.shop` web application. The application exposes sensitive internal details, including a full stack trace and error messages, in HTTP responses. This leakage can aid attackers in reconnaissance by revealing application internals, file paths, and potentially database or framework versions.

## Steps to Reproduce
1. Navigate to `https://www.lenshub.shop/` in a web browser or send a GET request using a tool like `curl`.
2. Observe that the server returns a verbose error page containing a stack trace and internal error details.
3. The sensitive information is visible directly in the response body without requiring authentication or special parameters.

## Impact
An attacker can leverage the disclosed information to:
- Identify the underlying technology stack (e.g., framework, language, database).
- Map internal file paths and directory structures.
- Discover potential injection points or misconfigurations.
- Accelerate the development of targeted exploits against the application.

This leakage violates the principle of least disclosure and significantly reduces the effort required for further attacks.

## Proof of Concept (payload in code block)
The following `curl` command triggers the error response:

```bash
curl -v https://www.lenshub.shop/
```

Example excerpt from the response (sanitized for brevity):

```
HTTP/1.1 500 Internal Server Error
...
<div class="stack-trace">
  <p>Error: Undefined variable: db_connection in /var/www/lenshub/app/controllers/ProductController.php:42</p>
  <p>Stack trace:</p>
  <pre>#0 /var/www/lenshub/app/core/Router.php(87): ProductController->index()
#1 /var/www/lenshub/public/index.php(23): Router->dispatch()</pre>
</div>
```

## Suggested Fix
- Implement custom error handling that returns generic, user-friendly error messages (e.g., "An unexpected error occurred. Please try again later.").
- Disable detailed error reporting in production environments (e.g., set `display_errors = Off` in PHP or equivalent for other frameworks).
- Log full error details server-side for debugging purposes, but never expose them to the client.
- Review and sanitize all error responses to ensure no sensitive data (file paths, SQL queries, stack traces) is leaked.

## Severity Justification
**Severity: High**  
Although this vulnerability does not directly allow data exfiltration or remote code execution, it exposes critical internal information that can be used to craft more sophisticated attacks. The ease of exploitation (no authentication or special payload required) and the potential to accelerate further compromise justify a High severity rating.