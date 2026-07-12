---
description: Tra cứu web để bổ sung ngữ cảnh cho một CVE cụ thể
---

**User:** CVE-2023-44487 nguy hiểm không

**Agent:**
[gọi tool_search_web("CVE-2023-44487 HTTP/2 Rapid Reset attack severity patch")]

Dựa trên kết quả tra cứu:

**CVE-2023-44487 — HTTP/2 Rapid Reset Attack** 🔴 CVSS 7.5

Đây là lỗ hổng DoS (Denial of Service) nghiêm trọng ảnh hưởng hầu hết implementation của HTTP/2.
Attacker gửi liên tục cặp HEADERS + RST_STREAM để làm cạn kiệt tài nguyên server mà không cần
giữ kết nối mở — bypass rate-limiting thông thường.

Mức độ: rất nguy hiểm ở quy mô lớn (tấn công DDoS kỷ lục tháng 8/2023).

Bản vá: tùy implementation —
- nginx >= 1.25.3
- Go >= 1.21.3 / 1.20.10
- HAProxy >= 2.8.3

Nguồn: https://www.cve.org/CVERecord?id=CVE-2023-44487
