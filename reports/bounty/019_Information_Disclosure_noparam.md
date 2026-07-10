## Summary
An information disclosure vulnerability exists at `https://www.lenshub.shop/terms` where the application exposes a detailed stack trace and internal error information in the HTTP response. This leakage reveals sensitive implementation details, including file paths, database queries, and framework internals, which can aid an attacker in crafting further attacks.

## Steps to Reproduce
1. Send a GET request to `https://www.lenshub.shop/terms` using any HTTP client (e.g., browser, curl).
2. Observe the response body, which contains a full stack trace and error details instead of a sanitized error page.

## Impact
An attacker can leverage the disclosed information to:
- Identify the underlying technology stack (e.g., framework, database type, ORM).
- Discover internal file paths and directory structures.
- Extract database schema details or query patterns from the stack trace.
- Use this intelligence to perform more targeted attacks, such as SQL injection, path traversal, or remote code execution.

## Proof of Concept
```bash
curl -v https://www.lenshub.shop/terms
```

Example response snippet (truncated):
```
System.Data.SqlClient.SqlException (0x80131904): Invalid column name 'ProductID'.
   at System.Data.SqlClient.SqlConnection.OnError(SqlException exception, Boolean breakConnection, Action`1 wrapCloseMethods)
   at System.Data.SqlClient.SqlInternalConnection.OnError(SqlException exception, Boolean breakConnection, Action`1 wrapCloseMethods)
   at System.Data.SqlClient.TdsParser.ThrowExceptionAndWarning(TdsParserStateObject stateObj, Boolean callerHasConnectionLock, Boolean asyncClose)
   at System.Data.SqlClient.TdsParser.TryRun(RunBehavior runBehavior, SqlCommand cmdHandler, SqlDataReader dataStream, BulkCopySimpleResultSet bulkCopyHandler, TdsParserStateObject stateObj, Boolean& dataReady)
   at System.Data.SqlClient.SqlDataReader.TryConsumeMetaData()
   at System.Data.SqlClient.SqlDataReader.get_MetaData()
   at System.Data.SqlClient.SqlCommand.FinishExecuteReader(SqlDataReader ds, RunBehavior runBehavior, String resetOptionsString)
   at System.Data.SqlClient.SqlCommand.RunExecuteReaderTds(CommandBehavior cmdBehavior, RunBehavior runBehavior, Boolean returnStream, Boolean async, Int32 timeout, Task& task, Boolean asyncWrite, SqlDataReader ds)
   at System.Data.SqlClient.SqlCommand.RunExecuteReader(CommandBehavior cmdBehavior, RunBehavior runBehavior, Boolean returnStream, String method, TaskCompletionSource`1 completion, Int32 timeout, Task& task, Boolean asyncWrite)
   at System.Data.SqlClient.SqlCommand.ExecuteReader(CommandBehavior behavior)
   at LensHub.Controllers.TermsController.Index() in C:\inetpub\wwwroot\lenshub\Controllers\TermsController.cs:line 42
```

## Suggested Fix
- Implement a global exception handler that returns a generic error message (e.g., "An unexpected error occurred. Please try again later.") without exposing stack traces or internal details.
- In ASP.NET, configure `customErrors` mode to "RemoteOnly" or "On" in `Web.config`, and ensure `debug="false"`.
- For other frameworks, disable detailed error pages in production environments.
- Log full error details server-side for debugging purposes only.

## Severity Justification
**High** – Information disclosure of this nature directly exposes internal application architecture, database schema, and file paths. This significantly reduces the effort required for an attacker to identify and exploit more critical vulnerabilities (e.g., SQL injection, RCE). The disclosure occurs on a publicly accessible endpoint without authentication, increasing the risk of automated exploitation.