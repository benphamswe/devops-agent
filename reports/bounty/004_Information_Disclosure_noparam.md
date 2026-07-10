## Summary
An information disclosure vulnerability exists on the `https://www.lenshub.shop/products` endpoint. When a malformed or unexpected request is sent, the application returns a verbose stack trace containing internal server paths, database query fragments, and framework version details. This leakage aids attackers in reconnaissance for further exploitation.

## Steps to Reproduce
1. Send a GET request to `https://www.lenshub.shop/products` with an invalid query parameter (e.g., `?id=invalid`).
2. Observe the response body contains a full stack trace with sensitive internal data.

## Impact
- Exposure of internal file paths (e.g., `/var/www/html/app/controllers/ProductController.php`).
- Disclosure of database schema hints (e.g., column names, table prefixes).
- Framework version and configuration details (e.g., Laravel version, debug mode status).
- Enables attackers to craft targeted attacks (e.g., SQL injection, LFI) using leaked context.

## Proof of Concept (payload in code block)
```http
GET /products?id=invalid HTTP/1.1
Host: www.lenshub.shop
User-Agent: Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/91.0.4472.124 Safari/537.36
Accept: */*
```

**Response snippet:**
```
SQLSTATE[42S22]: Column not found: 1054 Unknown column 'invalid' in 'where clause' (SQL: select * from `products` where `id` = 'invalid' limit 1)
#0 /var/www/html/vendor/laravel/framework/src/Illuminate/Database/Connection.php(678): PDOException->(...)
#1 /var/www/html/app/controllers/ProductController.php(42): Product::findOrFail('invalid')
...
```

## Suggested Fix
- Disable debug mode in production (`APP_DEBUG=false` in `.env`).
- Implement custom error handlers that return generic messages (e.g., "An error occurred").
- Log full stack traces server-side only, never expose them to clients.
- Validate and sanitize all input parameters before processing.

## Severity Justification
**High** – Information disclosure of this nature directly facilitates privilege escalation, data theft, and further exploitation. The leaked stack trace reveals internal architecture, database structure, and framework details, significantly reducing the effort required for an attacker to compromise the application.