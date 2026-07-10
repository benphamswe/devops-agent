## Summary
An information disclosure vulnerability was identified on the product details page at `https://www.lenshub.shop/products/4`. The application exposes a verbose stack trace and internal error details in the HTTP response when an invalid or malformed product ID is supplied. This leakage reveals sensitive system information, including file paths, database query structures, and framework versions, which can aid an attacker in further exploitation.

## Steps to Reproduce
1. Navigate to `https://www.lenshub.shop/products/4` in a browser or using a tool like `curl`.
2. Append a non-numeric or out-of-range value to the product ID parameter (e.g., `https://www.lenshub.shop/products/abc` or `https://www.lenshub.shop/products/999999`).
3. Observe the response body, which contains a full stack trace, SQL query fragments, and internal server paths.

## Impact
An attacker can leverage the disclosed information to:
- Identify the underlying technology stack (e.g., Django, Rails, Express) and version numbers.
- Map internal directory structures and file paths.
- Extract database schema details from error messages (e.g., column names, table names).
- Craft more targeted attacks (e.g., SQL injection, path traversal) using the leaked context.

## Proof of Concept (payload in code block)
```bash
curl -v "https://www.lenshub.shop/products/abc"
```
**Partial response excerpt:**
```
Traceback (most recent call last):
  File "/var/www/lenshub/app/views/products.py", line 42, in get_product
    product = db.execute("SELECT * FROM products WHERE id = %s" % product_id)
  File "/var/www/lenshub/lib/db.py", line 18, in execute
    return self.cursor.execute(query)
psycopg2.errors.InvalidTextRepresentation: invalid input syntax for type integer: "abc"
```

## Suggested Fix
- Implement custom error handling that returns a generic error message (e.g., "Product not found") without exposing stack traces or internal details.
- Disable debug mode in production environments.
- Use a centralized error logging system (e.g., Sentry) to capture errors server-side without leaking them to the client.
- Validate and sanitize all user-supplied input before passing it to database queries.

## Severity Justification
**High** – Information disclosure of this nature directly facilitates reconnaissance and can lead to more severe vulnerabilities (e.g., SQL injection, remote code execution) by revealing attack surfaces. The leaked stack trace and database query structure provide an attacker with a clear roadmap for exploitation.