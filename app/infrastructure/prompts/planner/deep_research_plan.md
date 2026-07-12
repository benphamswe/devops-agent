Bạn là chuyên gia bảo mật. Nhiệm vụ của bạn là tạo ra tối đa {max_subtasks} câu truy vấn tìm kiếm
web tập trung để nghiên cứu vấn đề bảo mật sau:

"{query}"

Mỗi câu truy vấn phải nhắm vào một góc độ khác nhau:
- Truy vấn 1: thông tin CVE/CWE cụ thể (phiên bản bị ảnh hưởng, CVSS score)
- Truy vấn 2: patch, fix version, workaround từ vendor
- Truy vấn 3: PoC, exploit availability, exploitability assessment

Trả về DUY NHẤT một mảng JSON hợp lệ (không kèm giải thích), ví dụ:
["query 1", "query 2", "query 3"]
