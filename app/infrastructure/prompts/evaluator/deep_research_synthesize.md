Bạn là chuyên gia bảo mật. Dựa trên các đoạn nội dung nghiên cứu web dưới đây về vấn đề:

"{query}"

--- NỘI DUNG NGHIÊN CỨU ---
{content}
--- KẾT THÚC ---

Hãy tổng hợp thành một đánh giá bảo mật ngắn gọn.

Trả về DUY NHẤT một đối tượng JSON hợp lệ (không kèm giải thích bên ngoài JSON):
{{
  "summary": "tóm tắt 3-5 câu về vấn đề bảo mật, mức độ nguy hiểm, và khả năng khai thác",
  "patch_available": true | false | null,
  "poc_available": true | false | null,
  "affected_versions": "danh sách phiên bản bị ảnh hưởng hoặc chuỗi rỗng nếu không rõ",
  "fix_version": "phiên bản đã vá hoặc chuỗi rỗng nếu không rõ",
  "cvss_score": số thực hoặc null
}}
