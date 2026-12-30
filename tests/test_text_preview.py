import asyncio
import json
from io import BytesIO

import httprint
from pypdf import PdfReader
from tornado.testing import AsyncHTTPTestCase
from tornado.web import Application


class TestTextPreview(AsyncHTTPTestCase):
    def get_app(self):
        return Application([
            ('/api/text-preview', httprint.TextPreviewHandler,
             {'capacity': asyncio.Semaphore(1)}),
        ])

    def preview(self, **options):
        return self.fetch(
            '/api/text-preview', method='POST', body=json.dumps(options),
            headers={'Content-Type': 'application/json'},
        )

    def test_preview_renders_numbered_pages_in_both_text_modes(self):
        for markdown in (True, False):
            response = self.preview(
                text='# Title\n\n' + 'Sample paragraph.\n\n' * 80,
                markdown=markdown, font_size=16,
            )
            assert response.code == 200
            assert response.headers['Content-Type'] == 'application/pdf'
            assert response.headers['Cache-Control'] == 'no-store'
            pages = PdfReader(BytesIO(response.body)).pages
            assert len(pages) > 1
            assert round(float(pages[0].mediabox.width)) == 595
            assert round(float(pages[0].mediabox.height)) == 842
            title = 'Title' if markdown else '# Title'
            assert pages[0].extract_text().splitlines()[0] == title
            for number, page in enumerate(pages, start=1):
                assert page.extract_text().splitlines()[-1] == f'{number} / {len(pages)}'

    def test_rejects_invalid_text_options(self):
        for options in ({'text': ' '}, {'text': 42}, {'text': 'text', 'markdown': 'false'},
                        {'text': 'text', 'font_size': True}, {'text': 'text', 'font_size': 25}):
            assert self.preview(**options).code == 400
