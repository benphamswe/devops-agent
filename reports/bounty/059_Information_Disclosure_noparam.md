## Summary
An information disclosure vulnerability exists at `https://www.lenshub.shop/products/5` where the application exposes a full stack trace and internal error details in the HTTP response. This leakage reveals sensitive system information, including file paths, database queries, and framework internals, which can aid an attacker in further exploitation.

## Steps to Reproduce
1. Send a GET request to `https://www.lenshub.shop/products/5` using a browser or tool like `curl`.
2. Observe the response body, which contains a verbose error message with a stack trace.
3. The stack trace includes internal file paths, SQL query fragments, and framework version details.

## Impact
An attacker can leverage the disclosed information to:
- Map the application’s directory structure and identify configuration files.
- Understand the underlying technology stack (e.g., framework, database type).
- Craft targeted attacks such as SQL injection or path traversal based on exposed query patterns.
- Increase the likelihood of successful exploitation of other vulnerabilities.

## Proof of Concept (payload in code block)
```
GET /products/5 HTTP/1.1
Host: www.lenshub.shop

Response (truncated):
HTTP/1.1 500 Internal Server Error
Content-Type: text/html

<div class="trace">
  <h2>An error occurred</h2>
  <p><strong>Type:</strong> Doctrine\DBAL\Exception\DriverException</p>
  <p><strong>Message:</strong> An exception occurred while executing 'SELECT * FROM products WHERE id = ?' with params [5]: SQLSTATE[42S02]: Base table or view not found: 1146 Table 'lenshub.products' doesn't exist</p>
  <p><strong>File:</strong> /var/www/html/vendor/doctrine/dbal/lib/Doctrine/DBAL/DBALException.php</p>
  <p><strong>Line:</strong> 128</p>
  <pre>#0 /var/www/html/vendor/doctrine/dbal/lib/Doctrine/DBAL/Connection.php(331): Doctrine\DBAL\DBALException::driverExceptionDuringQuery()</pre>
  <pre>#1 /var/www/html/src/Repository/ProductRepository.php(45): Doctrine\DBAL\Connection->executeQuery()</pre>
  <pre>#2 /var/www/html/src/Controller/ProductController.php(22): App\Repository\ProductRepository->find()</pre>
</div>
```

## Suggested Fix
- Disable detailed error reporting in production environments (set `display_errors` to `Off` and `log_errors` to `On` in PHP, or equivalent for other frameworks).
- Implement a custom error handler that returns a generic error message (e.g., "An internal error occurred. Please try again later.") without exposing stack traces or internal paths.
- Log full error details server-side for debugging, but never send them to the client.

## Severity Justification
**High** – Information disclosure of this nature significantly reduces the effort required for an attacker to identify and exploit other vulnerabilities. The exposed database query structure and file paths provide a roadmap for targeted attacks, increasing the overall risk to the application and its data.