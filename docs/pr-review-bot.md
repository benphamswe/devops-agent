# PR Review Bot — Tự động Review Bảo Mật trên GitHub Pull Request

## Tổng quan

PR Review Bot là tính năng tích hợp bảo mật trực tiếp vào vòng đời code review. Khi developer mở Pull Request, hệ thống **tự động phân tích** các file thay đổi, đối chiếu với cơ sở dữ liệu findings bảo mật, và **post comment review** lên PR trong vài giây — không cần thao tác thủ công.

Đây là bước hiện thực hóa nguyên lý **Shift Left Security**: đưa phân tích bảo mật vào sớm nhất có thể trong vòng đời phát triển, ngay tại thời điểm code được review chứ không phải sau khi merge.

---

## Luồng hoạt động

```
Developer mở Pull Request trên GitHub
          │
          │  GitHub gửi webhook event (pull_request: opened)
          │  POST https://<server>/webhook/github
          │  Header: X-Hub-Signature-256: sha256=<HMAC>
          ▼
┌─────────────────────────────────────────────────────┐
│               DevSec Agent — Webhook Handler         │
│                                                     │
│  1. Verify chữ ký HMAC-SHA256                       │
│     hmac(GITHUB_WEBHOOK_SECRET, body) == signature  │
│     → Từ chối nếu không khớp (401 Unauthorized)     │
│                                                     │
│  2. Parse payload                                   │
│     pr_number, pr_title, pr_author, owner, repo     │
│                                                     │
│  3. Return 202 Accepted ngay lập tức                │
│     (GitHub không bị timeout chờ phân tích)         │
│                                                     │
│  4. Kick off review task bất đồng bộ (asyncio)      │
└──────────────────────┬──────────────────────────────┘
                       │ background task
                       ▼
┌─────────────────────────────────────────────────────┐
│               PR Reviewer Service                    │
│                                                     │
│  Bước 1: Lấy danh sách files thay đổi               │
│  GET /repos/{owner}/{repo}/pulls/{n}/files          │
│  → ["src/auth/login.js", "api/user.py", ...]        │
│                                                     │
│  Bước 2: Query PostgreSQL                           │
│  SELECT findings WHERE file_path IN (changed_files) │
│    AND status IN ('pending_review', 'ai_analyzed')  │
│  → Danh sách findings liên quan đến PR này          │
│                                                     │
│  Bước 3: LLM phân tích (DeepSeek/Gemini/...)        │
│  Input: PR title + changed files + findings         │
│  → Review comment tiếng Việt + gợi ý fix            │
│                                                     │
│  Bước 4: Post comment lên GitHub PR                 │
│  POST /repos/{owner}/{repo}/issues/{n}/comments     │
└──────────────────────┬──────────────────────────────┘
                       │
                       ▼
          GitHub PR nhận comment từ @devsec-agent
```

### Ví dụ comment được tạo tự động

```
## 🤖 DevSec Agent — Security Review

**Findings liên quan:** 1 high, 2 medium

---

### Tóm tắt

PR này thay đổi 3 files có liên quan đến 3 findings bảo mật chưa được giải quyết.

### 🟠 HIGH — #45 `semgrep.sql-injection`
- **File:** `src/api/user.py:134`
- **Vấn đề:** Câu query SQL dùng string concatenation với user input
- **Gợi ý:** Dùng parameterized query hoặc ORM

### 🟡 MEDIUM — #52 `trivy.CVE-2024-28863`
- **File:** `package.json`
- **Vấn đề:** Dependency `tar` phiên bản 6.1.0 có lỗ hổng Path Traversal
- **Gợi ý:** Nâng lên `tar >= 6.2.1`

### Khuyến nghị

⚠️ **Nên fix finding #45 trước khi merge** — lỗ hổng SQL Injection có thể bị khai thác trực tiếp.

---
*Tự động bởi DevSec Agent • `/explain <id>` để xem chi tiết*
```

---

## Bảo mật tích hợp

### Xác thực chữ ký HMAC-SHA256

GitHub ký mỗi webhook request bằng HMAC-SHA256 với secret key chỉ server biết. Server verify trước khi xử lý bất kỳ nội dung nào — ngăn chặn bên thứ ba giả mạo PR events.

```
GitHub → POST /webhook/github
         Header: X-Hub-Signature-256: sha256=abc123...

Server: hmac(GITHUB_WEBHOOK_SECRET, raw_body, sha256) == "abc123..."
        → ✅ Hợp lệ → xử lý
        → ❌ Không khớp → 401 Unauthorized
```

### Non-blocking webhook

Server trả `202 Accepted` ngay lập tức, toàn bộ phân tích chạy trong background task. GitHub không bị timeout (30s limit) dù LLM mất 10–20 giây phân tích.

---

## Điểm nổi bật so với các hệ thống thông thường

### So với comment thủ công

| | Thủ công | DevSec Agent PR Bot |
|---|---|---|
| **Thời gian phát hiện** | Khi reviewer nhớ kiểm tra | Tự động ngay khi mở PR |
| **Phạm vi kiểm tra** | Phụ thuộc kinh nghiệm reviewer | Toàn bộ findings trong DB |
| **Ngôn ngữ** | Tiếng Anh (thường) | Tiếng Việt, dễ đọc |
| **Consistency** | Mỗi người review khác nhau | Cùng tiêu chuẩn mỗi PR |

### So với GitHub Code Scanning (native)

| | GitHub Code Scanning | DevSec Agent PR Bot |
|---|---|---|
| **Nguồn dữ liệu** | Chạy scan mới khi mở PR | Tận dụng findings đã có từ CI trước đó |
| **Thời gian** | 5–15 phút chờ scan | < 30 giây (query DB sẵn có) |
| **Context** | Chỉ hiện rule ID + location | Giải thích tiếng Việt + gợi ý fix cụ thể |
| **Tích hợp** | Chỉ trên GitHub UI | Liên thông với Slack ChatOps |

### So với SonarQube PR decoration

| | SonarQube PR Decoration | DevSec Agent PR Bot |
|---|---|---|
| **Hạ tầng** | Cần SonarQube server riêng | Tích hợp sẵn trong DevSec Agent |
| **Chi phí** | Enterprise license cho private repo | Chi phí LLM API (~$0.01/review) |
| **Ngôn ngữ hỗ trợ** | Java, JS, Python, ... (có giới hạn) | Bất kỳ — phân tích dựa trên findings đã normalize |
| **Customization** | Cần cấu hình phức tạp | Sửa system prompt là đổi được hành vi |

---

## Cấu hình

### Thêm webhook trên GitHub

```
repo → Settings → Webhooks → Add webhook
  Payload URL:   https://<server>/webhook/github
  Content type:  application/json
  Secret:        <GITHUB_WEBHOOK_SECRET>  (same value in .env)
  Events:        Pull requests
```

### Biến môi trường

```env
GITHUB_WEBHOOK_SECRET=<random 40-char hex>
```

```bash
# Tạo secret
python3 -c "import secrets; print(secrets.token_hex(20))"
```

---

## Giới hạn hiện tại & hướng phát triển

| Giới hạn | Hướng phát triển |
|---|---|
| Chỉ đối chiếu findings **đã có trong DB** | Trigger inline Semgrep scan ngay trên diff của PR |
| Không re-comment khi PR cập nhật | Handle `synchronize` event, update comment cũ thay vì post mới |
| Không block merge | Tích hợp GitHub Required Status Check — fail nếu có critical unresolved |
| Memory per-thread chỉ trong RAM | Migrate sang PostgresSaver để memory tồn tại qua restart |
