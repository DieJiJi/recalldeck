from __future__ import annotations

from recalldeck.markdown_import import parse_markdown

SAMPLE_MD = """# English Vocabulary
> 引用行应该被忽略

---

### 骨架核心
1. **1840 鸦片战争 → 1842《南京条约》**
   核心：中国开始沦为半殖民地半封建社会。
   得分关键词：开始沦为、半殖民地半封建
2. **1856–1860 第二次鸦片战争 →《北京条约》**
   核心：半殖民地化程度加深。
3. **1894–1895 甲午中日战争 →《马关条约》**
   核心：大大加深了半殖民地化程度。
4. **1900 八国联军侵华 → 1901《辛丑条约》**
   核心：完全沦为半殖民地半封建社会。
5. **1911 辛亥革命**
   核心：推翻清王朝统治，结束两千多年封建帝制。
6. **1919 五四运动**
   核心：中国新民主主义革命的开端。
"""


def test_parse_numbered_bold_six_entries() -> None:
    entries = parse_markdown(SAMPLE_MD)
    assert len(entries) == 6
    assert "1840 鸦片战争" in entries[0]["title"]
    assert entries[0]["chapter_path"] == "English Vocabulary > 骨架核心"
    assert "得分关键词" in entries[0]["body"]
    assert entries[0]["raw"].startswith("1. **1840 鸦片战争")
    assert "1919 五四运动" in entries[5]["title"]


def test_parse_bullets_and_ignore_quotes() -> None:
    md = """## 术语
> 忽略这条引用
***
- **洋务运动** 自强求富的早期探索。
- 戊戌变法：一次资产阶级改良运动。
"""
    entries = parse_markdown(md)
    assert len(entries) == 2
    assert entries[0]["title"] == "洋务运动"
    assert "自强求富" in entries[0]["body"]
    assert entries[1]["title"] == "戊戌变法"
    assert "改良运动" in entries[1]["body"]


def test_fallback_paragraphs_under_heading() -> None:
    md = """# 第一章
第一段核心内容。

第二段补充说明。
"""
    entries = parse_markdown(md)
    assert len(entries) == 2
    assert entries[0]["title"] == "第一章"
    assert "第一段" in entries[0]["body"]
    assert "第二段" in entries[1]["body"]
