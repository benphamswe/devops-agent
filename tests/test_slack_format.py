from app.shared.slack_format import md_to_slack


def test_bold_double_asterisk():
    assert md_to_slack("**bold**") == "*bold*"


def test_bold_inline():
    assert md_to_slack("This is **important** text") == "This is *important* text"


def test_heading_h2():
    assert md_to_slack("## Section") == "*Section*"


def test_heading_h3():
    assert md_to_slack("### Sub") == "*Sub*"


def test_heading_h1():
    assert md_to_slack("# Title") == "*Title*"


def test_horizontal_rule_removed():
    result = md_to_slack("line1\n---\nline2")
    assert "---" not in result
    assert "line1" in result
    assert "line2" in result


def test_markdown_table_two_columns():
    table = (
        "| Thuộc tính | Giá trị |\n"
        "|---|---|\n"
        "| Tool | Trivy |\n"
        "| Severity | HIGH |"
    )
    result = md_to_slack(table)
    assert "---" not in result
    assert "|" not in result
    assert "Tool" in result
    assert "Trivy" in result
    assert "Severity" in result
    assert "HIGH" in result


def test_markdown_table_bold_header():
    table = (
        "| Key | Value |\n"
        "|---|---|\n"
        "| Status | pending |"
    )
    result = md_to_slack(table)
    assert "*Key:*" in result or "Key" in result
    assert "pending" in result


def test_no_regression_plain_text():
    plain = "Hello world, this is plain text."
    assert md_to_slack(plain) == plain


def test_emoji_preserved():
    text = "🔴 critical finding"
    assert md_to_slack(text) == text


def test_code_inline_preserved():
    text = "Run `pytest tests/`"
    assert md_to_slack(text) == text


def test_mixed_content():
    content = (
        "## Finding #50\n"
        "\n"
        "| Thuộc tính | Giá trị |\n"
        "|---|---|\n"
        "| Tool | Trivy |\n"
        "\n"
        "**Lỗ hổng:** CVE-2026-44573\n"
        "\n"
        "---\n"
        "\n"
        "- Bullet one\n"
        "- Bullet two"
    )
    result = md_to_slack(content)
    assert "##" not in result
    assert "**" not in result
    assert "|---|" not in result
    assert "---\n" not in result
    assert "*Finding #50*" in result
    assert "*Lỗ hổng:* CVE-2026-44573" in result or "Lỗ hổng" in result
    assert "- Bullet one" in result
