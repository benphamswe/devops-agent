## Summary
An information disclosure vulnerability was identified on the `lenshub.shop` web application. The application exposes sensitive internal details, including a stack trace and error messages, in HTTP responses. This leakage can aid attackers in reconnaissance and further exploitation.

## Steps to Reproduce
1. Navigate to `https://www.lenshub.shop` using a web browser or tool like `curl`.
2. Send a crafted request that triggers an unhandled exception (e.g., by providing an invalid parameter or malformed input).
3. Observe the response body, which contains a full stack trace, file paths, and internal error details.

## Impact
An attacker can leverage the disclosed information to:
- Identify the server-side technology stack and framework versions.
- Discover internal file paths and directory structures.
- Pinpoint vulnerable code paths for targeted attacks.
- Bypass security controls by understanding error handling logic.

This significantly reduces the effort required to find and exploit other vulnerabilities.

## Proof of Concept (payload in code block)
The following `curl` command triggers the error and reveals the stack trace:

```bash
curl -v "https://www.lenshub.shop/?invalid_param=test"
```

Example response snippet (sanitized for brevity):

```
HTTP/1.1 500 Internal Server Error
Content-Type: text/html

<h1>Internal Server Error</h1>
<pre>
System.Exception: Invalid input
   at LensHub.Controllers.HomeController.Index(String param) in C:\inetpub\wwwroot\LensHub\Controllers\HomeController.cs:line 42
   at lambda_method(Closure , Object , Object[] )
   at Microsoft.AspNetCore.Mvc.Infrastructure.ActionMethodExecutor.SyncActionResultExecutor.Execute(IActionResultTypeMapper mapper, ObjectMethodExecutor executor, object controller, object[] arguments)
   ...
</pre>
```

## Suggested Fix
- Implement global exception handling to return generic error pages (e.g., a static "500 Internal Server Error" page) without stack traces.
- Disable detailed error messages in production by setting `ASPNETCORE_ENVIRONMENT` to `Production` and configuring `UseDeveloperExceptionPage` only in development.
- Sanitize all error responses to exclude file paths, line numbers, and internal variable values.

## Severity Justification
**High** – Information disclosure of this nature (stack traces with file paths and framework details) provides attackers with critical reconnaissance data, enabling more precise and severe attacks. While not directly exploitable for data breach, it substantially increases the risk of successful exploitation of other vulnerabilities.