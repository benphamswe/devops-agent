## Summary
An information disclosure vulnerability exists at `https://www.lenshub.shop/products/1` where the application exposes a full stack trace and internal error details in the HTTP response. This leakage reveals sensitive implementation information, including file paths, database queries, and framework internals, which can aid an attacker in crafting further attacks.

## Steps to Reproduce
1. Send a GET request to `https://www.lenshub.shop/products/1` using a browser or tool like `curl`.
2. Observe that the response contains a verbose error message with a stack trace, including file paths, line numbers, and SQL query fragments.
3. No special payload or authentication is required; the disclosure occurs on a standard product page request.

## Impact
An attacker can leverage the exposed stack trace to:
- Identify the underlying technology stack (e.g., PHP version, framework, database type).
- Discover absolute file paths on the server, enabling path traversal or LFI attacks.
- Extract database query patterns, potentially leading to SQL injection.
- Map internal application logic and error handling weaknesses for privilege escalation or further exploitation.

## Proof of Concept (payload in code block)
The following `curl` command triggers the disclosure:

```bash
curl -i https://www.lenshub.shop/products/1
```

Example excerpt from the response (sanitized for brevity):

```
<br />
<b>Fatal error</b>:  Uncaught PDOException: SQLSTATE[42S02]: Base table or view not found: 1146 Table 'lenshub.products' doesn't exist in <b>/var/www/html/lenshub/app/models/Product.php</b> on line <b>45</b>
<br />
<b>Stack trace:</b>
#0 /var/www/html/lenshub/app/models/Product.php(45): PDO->query()
#1 /var/www/html/lenshub/app/controllers/ProductController.php(22): Product->find()
#2 /var/www/html/lenshub/public/index.php(15): ProductController->show()
#3 {main}
```

## Suggested Fix
- Disable `display_errors` and set `log_errors` to `On` in the PHP configuration (`php.ini`).
- Implement a custom error handler that returns a generic error message (e.g., "Something went wrong") without exposing stack traces or file paths.
- Ensure all database queries use prepared statements and that error messages are logged server-side only.
- Review and sanitize any other endpoints that may leak similar information.

## Severity Justification
**High** – The vulnerability directly exposes internal server paths, database schema details, and framework structure. This information significantly reduces the effort required for an attacker to identify and exploit more critical vulnerabilities (e.g., SQL injection, file inclusion). The disclosure occurs without authentication or special conditions, making it easily discoverable and exploitable.