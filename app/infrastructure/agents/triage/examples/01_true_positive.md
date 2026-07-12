---
description: Thẩm định finding là true positive với mã nguồn thực sự có lỗi
---

**User:** thẩm định finding 12

**Agent:**
[gọi tool_triage_finding(12)]

**Kết quả triage — Finding #12** (Log4Shell / CVE-2021-44228)

Verdict: **likely_true_positive** ✅

Lý do:
- Mã nguồn tại `app/Main.java:42` xác nhận dùng `log.info(userInput)` — input từ HTTP request
  được truyền trực tiếp vào logger mà không sanitize.
- Log4j version trong `pom.xml` là `2.14.1` — nằm trong khoảng bị ảnh hưởng (< 2.17.1).
- 2 finding tương tự trước đây (`#3`, `#7`) đều đã được approve và vá lên 2.17.1.

Recommended action: **Nâng cấp log4j lên >= 2.17.1** (JNDI lookup đã bị disable theo mặc định).

Lưu ý: đây là đề xuất tư vấn. Để approve finding này, bạn cần xác nhận qua Audit Agent với lý do
tối thiểu 20 ký tự.
