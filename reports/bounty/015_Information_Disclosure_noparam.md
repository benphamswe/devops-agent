## Summary
An information disclosure vulnerability exists in the `/products` endpoint of `https://www.lenshub.shop`. The application exposes sensitive internal details—including a full stack trace and database error messages—in HTTP responses when a malformed or unexpected request is sent. This leakage can aid attackers in reconnaissance and further exploitation.

## Steps to Reproduce
1. Send a GET request to `https://www.lenshub.shop/products` with an invalid or malformed parameter (e.g., `?id=invalid`).
2. Observe the response body, which contains a verbose stack trace and database error details.
3. No authentication or special privileges are required.

## Impact
An attacker can obtain:
- Internal file paths (e.g., `/var/www/html/app/controllers/ProductController.php`)
- Database table and column names
- Framework version and configuration details
- SQL query structure

This information significantly reduces the effort required to craft targeted attacks such as SQL injection, path traversal, or server-side request forgery.

## Proof of Concept (payload in code block)
```http
GET /products?id=invalid HTTP/1.1
Host: www.lenshub.shop
User-Agent: Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36
Accept: text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8
```

Response snippet:
```
Fatal error: Uncaught PDOException: SQLSTATE[42S22]: Column not found: 1054 Unknown column 'invalid' in 'where clause' in /var/www/html/app/models/Product.php:45
Stack trace:
#0 /var/www/html/app/models/Product.php(45): PDO->query()
#1 /var/www/html/app/controllers/ProductController.php(22): Product->findById()
#2 /var/www/html/public/index.php(15): ProductController->show()
```

## Suggested Fix
- Disable `display_errors` and `display_startup_errors` in production PHP configuration.
- Implement a global exception handler that returns a generic error message (e.g., "An error occurred. Please try again later.").
- Log detailed errors server-side only (e.g., to a file or monitoring system) and never expose them to the client.
- Validate and sanitize all user-supplied input before using it in database queries.

## Severity Justification
**High** – The exposed information includes internal file paths, database schema details, and framework internals. This directly enables an attacker to craft more precise and damaging attacks (e.g., SQL injection, LFI). No authentication is required, and the vulnerability is trivial to reproduce.