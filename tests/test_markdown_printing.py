import importlib.util
from pathlib import Path
import shutil
import subprocess

import pytest
from playwright.sync_api import sync_playwright
from pypdf import PdfReader


ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('httprint', ROOT / 'httprint.py')
httprint = importlib.util.module_from_spec(spec)
spec.loader.exec_module(httprint)


@pytest.mark.parametrize('markdown', [True, False])
def test_text_conversion_creates_pdf(tmp_path, monkeypatch, markdown):
    monkeypatch.syspath_prepend(str(ROOT))
    source = tmp_path / 'text.txt'
    source.write_text('# Title\n\n**Bold** and 中文\n\n- Item\n', encoding='utf-8')
    output = tmp_path / 'text.pdf'
    handler = httprint.UploadHandler.__new__(httprint.UploadHandler)
    assert handler.convert_txt_to_pdf(str(source), str(output), markdown=markdown) == (True, None)
    assert output.read_bytes().startswith(b'%PDF-')


@pytest.mark.skipif(not shutil.which('pdftotext'), reason='pdftotext unavailable')
@pytest.mark.parametrize('markdown,expected', [(True, 'Title'), (False, '# Title')])
def test_markdown_option_controls_printed_text(tmp_path, monkeypatch, markdown, expected):
    monkeypatch.syspath_prepend(str(ROOT))
    source = tmp_path / 'text.txt'
    source.write_text('# Title\n\n**Bold** <script>alert(1)</script>\n', encoding='utf-8')
    output = tmp_path / 'text.pdf'
    handler = httprint.UploadHandler.__new__(httprint.UploadHandler)
    assert handler.convert_txt_to_pdf(str(source), str(output), markdown=markdown) == (True, None)
    result = subprocess.run(['pdftotext', str(output), '-'], capture_output=True, text=True, check=True)
    assert result.stdout.splitlines()[0] == expected
    assert '<script>alert(1)</script>' in result.stdout
    assert ('**Bold**' in result.stdout) is (not markdown)


def test_markdown_tables_and_long_code_paginate(tmp_path, monkeypatch):
    monkeypatch.syspath_prepend(str(ROOT))
    source = tmp_path / 'text.txt'
    source.write_text(
        '# 中文标题\n\n> 引用\n\n1. first\n2. second\n\n'
        '| 名称 | 数量 |\n| --- | --- |\n| 测试 | 2 |\n\n'
        '```\n' + '    long code & <tag>\n' * 150 + '```\n', encoding='utf-8',
    )
    output = tmp_path / 'text.pdf'
    handler = httprint.UploadHandler.__new__(httprint.UploadHandler)
    assert handler.convert_txt_to_pdf(str(source), str(output)) == (True, None)
    assert output.read_bytes().count(b'/Type /Page\n') > 1


def test_conversion_reports_missing_source(tmp_path):
    handler = httprint.UploadHandler.__new__(httprint.UploadHandler)
    success, error = handler.convert_txt_to_pdf(str(tmp_path / 'missing.txt'), str(tmp_path / 'out.pdf'))
    assert success is False
    assert 'missing.txt' in error


@pytest.mark.parametrize('markdown', [True, False])
def test_text_conversion_accepts_custom_font_size(tmp_path, monkeypatch, markdown):
    monkeypatch.syspath_prepend(str(ROOT))
    source = tmp_path / 'text.txt'
    source.write_text('Custom font size\n', encoding='utf-8')
    output = tmp_path / 'text.pdf'
    handler = httprint.UploadHandler.__new__(httprint.UploadHandler)
    assert handler.convert_txt_to_pdf(
        str(source), str(output), markdown=markdown, font_size=16,
    ) == (True, None)
    assert output.read_bytes().startswith(b'%PDF-')


def test_mermaid_diagrams_render_in_markdown_pdf(tmp_path):
    with sync_playwright() as playwright:
        if not Path(playwright.chromium.executable_path).is_file():
            pytest.skip('Chromium unavailable')

    source = tmp_path / 'text.txt'
    source.write_text(
        '# Diagram examples\n\n'
        '```mermaid\nsequenceDiagram\n Alice->>Bob: Hello\n```\n\n'
        '```mermaid\nflowchart LR\n A[Start] --> B[Finish]\n```\n\n'
        '```mermaid\nstateDiagram-v2\n [*] --> Ready\n```\n\n'
        '```mermaid\nflowchart LR\n A[Missing bracket\n```\n\n'
        '```text\nsequenceDiagram is ordinary code here\n```\n',
        encoding='utf-8',
    )
    output = tmp_path / 'text.pdf'
    handler = httprint.UploadHandler.__new__(httprint.UploadHandler)
    assert handler.convert_txt_to_pdf(str(source), str(output)) == (True, None)
    pages = PdfReader(output).pages
    images = [image.image for page in pages for image in page.images]
    assert len(images) == 3
    assert all(image.width > 100 and image.height > 50 for image in images)
    text = '\n'.join(page.extract_text() for page in pages)
    assert 'Diagram examples' in text
    assert 'Alice->>Bob: Hello' not in text
    assert 'Mermaid diagram could not be rendered' in text
    assert 'A[Missing bracket' in text
    assert 'sequenceDiagram is ordinary code here' in text
    assert f'{len(pages)} / {len(pages)}' in text
