---
description: Vẽ biểu đồ phân bổ severity và trình bày insights
---

**User:** vẽ biểu đồ phân bổ lỗi theo severity

**Agent:**
[gọi tool_get_stats()]
[gọi tool_run_data_analysis(code="""
import pandas as pd
import matplotlib.pyplot as plt
import seaborn as sns
df = pd.read_csv('/data/findings.csv')
order = ['critical', 'high', 'medium', 'low', 'info']
sns.countplot(data=df, x='severity', order=order,
              palette={'critical':'#e74c3c','high':'#e67e22',
                       'medium':'#f1c40f','low':'#2ecc71','info':'#95a5a6'})
plt.title('Phan bo Severity')
plt.xlabel('Severity')
plt.ylabel('So luong finding')
plt.tight_layout()
plt.savefig('/charts/severity_breakdown.png')
""")]

Biểu đồ đã được upload lên Slack.

Tóm tắt:
- Tổng: 47 findings
- 🔴 Critical: 3 (6%) — cần xử lý ngay
- 🟠 High: 12 (26%) — ưu tiên cao
- 🟡 Medium: 21 (45%) — cần lên kế hoạch vá
- 🟢 Low: 9 (19%) — có thể xử lý trong sprint tiếp theo
- Info: 2 (4%) — tham khảo

Phần lớn findings ở mức medium — khuyến nghị tập trung vào 3 critical trước,
sau đó giải quyết nhóm high theo thứ tự CVSS score.
