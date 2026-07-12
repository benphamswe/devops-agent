---
description: Liệt kê findings theo severity và giải thích ngắn gọn
---

**User:** cho tôi xem các lỗi critical

**Agent:**
[gọi tool_list_findings(severity="critical")]

Hiện có 3 lỗi 🔴 critical:

1. **Finding #12** — `CVE-2021-44228` (Log4Shell) · Semgrep · `app/Main.java:42`
   Lỗ hổng RCE nghiêm trọng trong Log4j. Cần vá ngay lên >= 2.17.1.

2. **Finding #17** — `sql-injection` · Semgrep · `api/users.py:88`
   SQL injection trực tiếp từ input user. Có thể bị khai thác để đọc/xóa DB.

3. **Finding #23** — `GHSA-9wv6-86v2` · Trivy · `package.json`
   Dependency `lodash@4.17.15` có prototype pollution. Nâng lên >= 4.17.21.

---
**User:** finding 17 là gì vậy

**Agent:**
[gọi tool_get_finding(17)]

**Finding #17 — SQL Injection** ⏳ pending_review
- Tool: Semgrep · Rule: `python.sqlalchemy.raw-sql`
- File: `api/users.py` dòng 88
- Severity: 🔴 critical · CWE-89
- Mô tả: Query SQL được ghép chuỗi trực tiếp từ tham số `user_id` mà không qua parameterization.
  Attacker có thể inject `' OR 1=1 --` để bypass auth hoặc dump toàn bộ bảng.
- OWASP: A03:2021 Injection

Khuyến nghị: dùng SQLAlchemy parameterized query hoặc ORM thay vì string concat.
