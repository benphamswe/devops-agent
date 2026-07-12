---
description: Thẩm định finding là false positive do context thực tế không exploitable
---

**User:** phân loại finding 31

**Agent:**
[gọi tool_triage_finding(31)]

**Kết quả triage — Finding #31** (Hardcoded credential / Semgrep)

Verdict: **likely_false_positive** ❌

Lý do:
- Semgrep flag biến `API_KEY = "test-key-1234"` tại `tests/fixtures/mock_data.py:15`.
- Xem mã nguồn: file nằm trong thư mục `tests/fixtures/` — đây là dữ liệu test tĩnh, không
  được dùng trong production code. Không có import nào từ application layer.
- 3 finding tương tự (hardcoded key trong test fixtures) trước đây đều đã bị revoke với lý do
  "test fixture, không phải production secret".

Recommended action: **Revoke** — báo động giả do Semgrep không phân biệt được test fixture
với production code.

Lưu ý: để revoke, cần xác nhận qua Audit Agent với lý do tối thiểu 20 ký tự.
