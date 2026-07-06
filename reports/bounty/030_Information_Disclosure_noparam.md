## Summary
An information disclosure vulnerability exists at `https://www.lenshub.shop/cookies` where the application exposes a full stack trace and internal error details in the HTTP response. This leakage reveals sensitive implementation information, including file paths, database queries, and framework internals, which can aid an attacker in crafting further attacks.

## Steps to Reproduce
1. Send a GET request to `https://www.lenshub.shop/cookies` using any HTTP client (e.g., cURL, Burp Suite, browser).
2. Observe the response body, which contains a verbose stack trace with internal error messages.
3. The stack trace includes file paths, class names, and SQL query fragments.

## Impact
An attacker can leverage the disclosed information to:
- Identify the technology stack and framework versions for targeted exploitation.
- Map internal directory structures and file paths.
- Extract database schema details from error messages.
- Use the leaked context to craft injection or path traversal attacks.

This significantly reduces the effort required to compromise the application further.

## Proof of Concept (payload in code block)
```
GET /cookies HTTP/1.1
Host: www.lenshub.shop
User-Agent: Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36
Accept: */*
```

**Response (truncated):**
```
HTTP/1.1 500 Internal Server Error
Content-Type: text/html

<!DOCTYPE html>
<html>
<head><title>Error</title></head>
<body>
<h1>Internal Server Error</h1>
<pre>
System.Data.SqlClient.SqlException (0x80131904): Invalid column name 'user_secret'.
   at System.Data.SqlClient.SqlConnection.OnError(SqlException exception, Boolean breakConnection, Action`1 wrapCloseActions)
   at System.Data.SqlClient.SqlInternalConnection.OnError(SqlException exception, Boolean breakConnection, Action`1 wrapCloseActions)
   ...
   at LensHub.Controllers.CookiesController.Index() in D:\webapps\lenshub\controllers\CookiesController.cs:line 42
</pre>
</body>
</html>
```

## Suggested Fix
- Disable detailed error messages in production by setting `customErrors mode="RemoteOnly"` or equivalent in the application configuration.
- Implement a global exception handler that returns a generic error page without stack traces.
- Log errors server-side instead of exposing them to the client.
- Review and sanitize all error responses to ensure no sensitive data is leaked.

## Severity Justification
**Severity: High**  
Although no direct data breach occurs, the exposed stack trace reveals internal file paths, database column names, and framework details. This information enables an attacker to perform targeted attacks (e.g., SQL injection, path traversal) with a much higher success rate. The vulnerability requires no authentication and is trivially exploitable, meeting the criteria for High severity under common bug bounty rating guidelines.