#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""httprint - print files via web

Copyright 2019 Davide Alberani <da@mimante.net>

Licensed under the Apache License, Version 2.0 (the "License");
you may not use this file except in compliance with the License.
You may obtain a copy of the License at http://www.apache.org/licenses/LICENSE-2.0

Unless required by applicable law or agreed to in writing, software
distributed under the License is distributed on an "AS IS" BASIS,
WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
See the License for the specific language governing permissions and
limitations under the License.
"""

import asyncio
import os
import re
import time
import glob
import shutil
import logging
import subprocess
import multiprocessing as mp
import threading
import uuid
from types import SimpleNamespace

import yaml

from tornado.ioloop import IOLoop
import tornado.httpserver
import tornado.web
from tornado import gen, escape

import configparser

from url_preview import UrlPreviewError, render_url_pdf, validate_preview_url

try:
    from PIL import Image
    import img2pdf
    IMAGE_SUPPORT = True
except ImportError:
    IMAGE_SUPPORT = False

try:
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.units import mm
    from reportlab.pdfgen import canvas
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    TXT_SUPPORT = True
except ImportError:
    TXT_SUPPORT = False

# Check for LibreOffice availability
OFFICE_SUPPORT = False
LIBREOFFICE_CMD = None

def check_libreoffice():
    """Check if LibreOffice is available."""
    global OFFICE_SUPPORT, LIBREOFFICE_CMD

    # Try common LibreOffice command names
    for cmd in ['libreoffice', 'soffice', '/Applications/LibreOffice.app/Contents/MacOS/soffice']:
        try:
            result = subprocess.run([cmd, '--version'],
                                   capture_output=True,
                                   timeout=5,
                                   text=True)
            if result.returncode == 0:
                OFFICE_SUPPORT = True
                LIBREOFFICE_CMD = cmd
                logger.info(f"LibreOffice found: {cmd}")
                logger.info(f"Version: {result.stdout.strip()}")
                return True
        except (FileNotFoundError, subprocess.TimeoutExpired):
            continue

    logger.warning("LibreOffice not found. Office document support disabled.")
    return False

API_VERSION = '1.0'
QUEUE_DIR = 'queue'
ARCHIVE = True
ARCHIVE_DIR = 'archive'
PRINT_CMD = 'lp -n %(copies)s -o sides=%(sides)s -o media=%(media)s'
ARCHIVE_RETENTION_DAYS = 3

MAX_PAGES = 10

# Configure logging
logger = logging.getLogger()
logger.setLevel(logging.INFO)

# Add console handler if not already present
if not logger.handlers:
    console_handler = logging.StreamHandler()
    console_handler.setLevel(logging.DEBUG)
    formatter = logging.Formatter('%(asctime)s - %(levelname)s - %(message)s')
    console_handler.setFormatter(formatter)
    logger.addHandler(console_handler)

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
CONFIG_FILE_ENV = 'HTTPRINT_CONFIG'
CONFIG_DEFAULT_FILENAME = 'config.yaml'

DEFAULT_CONFIG = {
    'port': 7777,
    'address': '',
    'ssl_cert': os.path.join(BASE_DIR, 'ssl', 'httprint_cert.pem'),
    'ssl_key': os.path.join(BASE_DIR, 'ssl', 'httprint_key.pem'),
    'max_pages': MAX_PAGES,
    'queue_dir': QUEUE_DIR,
    'archive': ARCHIVE,
    'archive_dir': ARCHIVE_DIR,
    'archive_retention_days': ARCHIVE_RETENTION_DAYS,
    'pdf_only': True,
    'check_pdf_pages': True,
    'print_cmd': PRINT_CMD,
    'debug': False,
    'demo': False,
}


def load_config(path=None):
    """Load configuration from YAML, applying defaults."""
    if path is None:
        path = os.environ.get(CONFIG_FILE_ENV) or os.path.join(BASE_DIR, CONFIG_DEFAULT_FILENAME)

    data = {}
    if path and os.path.isfile(path):
        with open(path, 'r', encoding='utf-8') as fh:
            loaded = yaml.safe_load(fh) or {}
        if not isinstance(loaded, dict):
            raise RuntimeError("Configuration file must contain a mapping at the top level")
        data = loaded
    elif path and os.path.exists(path):
        raise RuntimeError(f"Configuration path exists but is not a file: {path}")

    config = DEFAULT_CONFIG.copy()
    for key, value in data.items():
        normalized_key = key.replace('-', '_')
        config[normalized_key] = value

    return SimpleNamespace(**config)

def normalize_page_ranges(page_spec, total_pages):
    """Validate and normalize a page specification string."""
    if page_spec is None or str(page_spec).strip() == '':
        return None
    if total_pages <= 0:
        raise ValueError('unknown document page count')
    parts = []
    for raw_part in str(page_spec).split(','):
        part = raw_part.strip()
        if not part:
            raise ValueError('invalid page specification format')
        if '-' in part:
            start_text, end_text = part.split('-', 1)
            start_text = start_text.strip()
            end_text = end_text.strip()
            if not start_text.isdigit() or not end_text.isdigit():
                raise ValueError('page ranges must be numeric')
            start = int(start_text)
            end = int(end_text)
            if start < 1 or end < 1:
                raise ValueError('page numbers must be >= 1')
            if start > end:
                raise ValueError('range start cannot exceed end')
            if end > total_pages:
                raise ValueError('page range exceeds document length')
            parts.append(f"{start}-{end}")
        else:
            if not part.isdigit():
                raise ValueError('page numbers must be numeric')
            page = int(part)
            if page < 1:
                raise ValueError('page numbers must be >= 1')
            if page > total_pages:
                raise ValueError('page number out of bounds')
            parts.append(str(page))
    return ','.join(parts)

re_pages = re.compile(r'^Pages:\s+(\d+)$', re.M | re.I)


class HTTPrintBaseException(Exception):
    """Base class for httprint custom exceptions.

    :param message: text message
    :type message: str
    :param status: numeric http status code
    :type status: int"""
    def __init__(self, message, status=400):
        super(HTTPrintBaseException, self).__init__(message)
        self.message = message
        self.status = status


class BaseHandler(tornado.web.RequestHandler):
    """Base class for request handlers."""
    log_request_body = True
    # A property to access the first value of each argument.
    arguments = property(lambda self: dict([(k, v[0].decode('utf-8'))
                                            for k, v in self.request.arguments.items()]))

    @property
    def clean_body(self):
        """Return a clean dictionary from a JSON body, suitable for a query on MongoDB.

        :returns: a clean copy of the body arguments
        :rtype: dict"""
        return escape.json_decode(self.request.body or '{}')

    def write_error(self, status_code, **kwargs):
        """Default error handler."""
        if isinstance(kwargs.get('exc_info', (None, None))[1], HTTPrintBaseException):
            exc = kwargs['exc_info'][1]
            status_code = exc.status
            message = exc.message
        else:
            message = 'internal error'
        self.build_error(message, status=status_code)

    def initialize(self, **kwargs):
        """Add every passed (key, value) as attributes of the instance."""
        for key, value in kwargs.items():
            setattr(self, key, value)

    def prepare(self):
        """Called before each request. Log request details if debug mode is enabled."""
        if hasattr(self, 'cfg') and self.cfg.debug:
            logger.debug("=" * 80)
            logger.debug(f"[REQUEST] {self.request.method} {self.request.uri}")
            logger.debug(f"[CLIENT] {self.request.remote_ip}")
            logger.debug(f"[HEADERS] {dict(self.request.headers)}")
            if self.request.body and self.log_request_body:
                # Only log body for non-file uploads (to avoid logging binary data)
                content_type = self.request.headers.get('Content-Type', '')
                if 'multipart/form-data' not in content_type:
                    logger.debug(f"[BODY] {self.request.body[:500]}")  # First 500 bytes
                else:
                    logger.debug(f"[BODY] <multipart/form-data - {len(self.request.body)} bytes>")

    def on_finish(self):
        """Called after request is finished. Log response details if debug mode is enabled."""
        if hasattr(self, 'cfg') and self.cfg.debug:
            logger.debug(f"[RESPONSE] Status: {self.get_status()}")
            logger.debug("=" * 80)

    def build_error(self, message='', status=400):
        """Build and write an error message.

        :param message: textual message
        :type message: str
        :param status: HTTP status code
        :type status: int
        """
        self.set_status(status)
        self.write({'error': True, 'message': message})

    def build_success(self, message='', status=200):
        """Build and write a success message.

        :param message: textual message
        :type message: str
        :param status: HTTP status code
        :type status: int
        """
        self.set_status(status)
        self.write({'error': False, 'message': message})

    def _clean_old_archives(self):
        """Remove archived files older than the configured retention window."""
        if not getattr(self.cfg, 'archive', False):
            return

        try:
            retention_days = int(getattr(self.cfg, 'archive_retention_days', ARCHIVE_RETENTION_DAYS))
        except (TypeError, ValueError):
            retention_days = ARCHIVE_RETENTION_DAYS

        if retention_days <= 0:
            return

        archive_dir = getattr(self.cfg, 'archive_dir', ARCHIVE_DIR)
        if not os.path.isdir(archive_dir):
            return

        cutoff = time.time() - retention_days * 86400
        for entry in os.scandir(archive_dir):
            try:
                if entry.is_file() and entry.stat().st_mtime < cutoff:
                    os.remove(entry.path)
                    logger.info(f"Removed archived file older than {retention_days} days: {entry.name}")
            except Exception as exc:
                logger.warning(f"Failed to remove archived file {entry.path}: {exc}")

    def _run(self, cmd, fname, callback=None):
        p = subprocess.Popen(cmd, close_fds=True)
        p.communicate()
        if callback:
            callback(cmd, fname, p)

    def _archive(self, cmd, fname, p):
        if os.path.isfile('%s.keep' % fname):
            return
        if self.cfg.archive:
            if not os.path.isdir(self.cfg.archive_dir):
                os.makedirs(self.cfg.archive_dir)
            # Drop stale archived files before storing new ones
            self._clean_old_archives()
            for fn in glob.glob(fname + '*'):
                shutil.move(fn, self.cfg.archive_dir)
        for fn in glob.glob(fname + '*'):
            try:
                os.unlink(fn)
            except Exception:
                pass

    def run_subprocess(self, cmd, fname, callback=None):
        """Execute the given action asynchronously.

        Use a thread to avoid multiprocessing pickling issues with bound methods
        under spawn start-method environments (e.g., macOS/Python 3.8+).
        """
        t = threading.Thread(target=self._run, args=(cmd, fname, callback), daemon=True)
        t.start()

    def print_file(self, fname, page_ranges=None):
        copies = 1
        sides = "two-sided-long-edge"
        media = "A4"

        config = configparser.ConfigParser()
        config.read(fname + '.info')
        printconf = config['print']
        copies = printconf.getint('copies')
        if copies < 1:
            copies = 1
        sides = printconf.get('sides')
        media = printconf.get('media')

        # Check if images were rotated (landscape orientation)
        # If so, and duplex is enabled, use short-edge duplex instead of long-edge
        has_rotated_images = printconf.get('has_rotated_images', 'false').lower() == 'true'
        if has_rotated_images and sides == 'two-sided-long-edge':
            sides = 'two-sided-short-edge'
            logger.info("Switching to short-edge duplex for rotated landscape images")

        print_cmd = self.cfg.print_cmd.split(' ')
        cmd = [x % {'copies': copies, 'sides': sides, 'media': media} for x in print_cmd]
        if page_ranges:
            cmd.extend(['-o', f'page-ranges={page_ranges}'])
        cmd.append(fname)
        print (cmd)

        # Demo mode: simulate printing without calling real printer
        if self.cfg.demo:
            import time
            simulated_job_id = f"demo-print-{int(time.time())}"
            logger.info("[DEMO MODE] Would execute print command:")
            logger.info("Command: %s", ' '.join(cmd))
            logger.info("File: %s", fname)
            logger.info("Copies: %d", copies)
            logger.info("Sides: %s", sides)
            logger.info("Media: %s", media)
            if page_ranges:
                logger.info("Page ranges: %s", page_ranges)
            logger.info("Simulated job ID: %s", simulated_job_id)
            # Still perform archiving if enabled
            # Create a mock process object for _archive callback
            class MockProcess:
                returncode = 0
            self._archive(cmd, fname, MockProcess())
        else:
            self.run_subprocess(cmd, fname, self._archive)

class UploadHandler(BaseHandler):
    """File upload handler."""
    def is_image_file(self, filename):
        """Check if file is an image based on extension."""
        if not IMAGE_SUPPORT:
            return False
        image_extensions = {'.jpg', '.jpeg', '.png', '.gif', '.bmp', '.tiff', '.tif'}
        ext = os.path.splitext(filename.lower())[1]
        return ext in image_extensions

    def convert_images_to_pdf(self, image_files, output_pdf):
        """Convert multiple images to a single PDF file with A4 page fitting.

        Landscape images (width > height) are rotated 90 degrees clockwise
        to ensure proper landscape printing output.

        Returns:
            tuple: (success: bool, has_rotated_images: bool)
                - success: True if conversion succeeded, False otherwise
                - has_rotated_images: True if any images were rotated for landscape orientation
        """
        if not IMAGE_SUPPORT:
            raise Exception("Image support not available. Please install Pillow and img2pdf.")

        try:
            # Process images: detect landscape orientation and rotate if needed
            processed_files = []
            rotated_temp_files = []
            has_rotated_images = False

            for img_path in image_files:
                try:
                    with Image.open(img_path) as img:
                        width, height = img.size

                        # Check if image is landscape (width > height)
                        if width > height:
                            # Rotate landscape image 90 degrees clockwise for proper printing
                            rotated_img = img.rotate(-90, expand=True)

                            # Save rotated image to temporary file with same extension
                            # Extract the original file extension to preserve format
                            base_name, ext = os.path.splitext(img_path)
                            temp_rotated_path = base_name + '_rotated' + ext
                            rotated_img.save(temp_rotated_path)
                            processed_files.append(temp_rotated_path)
                            rotated_temp_files.append(temp_rotated_path)
                            has_rotated_images = True

                            logger.info("Rotated landscape image: %s (%dx%d -> %dx%d)",
                                       img_path, width, height, height, width)
                        else:
                            # Portrait or square image - use as is
                            processed_files.append(img_path)
                except Exception as e:
                    logger.error("Error processing image %s: %s", img_path, e)
                    # If we can't process the image, use it as-is
                    processed_files.append(img_path)

            # A4 size in points (1 inch = 72 points)
            # A4 portrait: 210mm × 297mm = 595.28 × 841.89 points
            a4_portrait = (img2pdf.mm_to_pt(210), img2pdf.mm_to_pt(297))

            # Use layout_fun to ensure images fit within A4 page
            # This method correctly scales images to fit the page while maintaining aspect ratio
            layout_fun = img2pdf.get_layout_fun(a4_portrait)

            with open(output_pdf, 'wb') as f:
                f.write(img2pdf.convert(
                    processed_files,
                    layout_fun=layout_fun,
                    rotation=img2pdf.Rotation.ifvalid
                ))

            logger.info("Converted %d image(s) to PDF with A4 page fitting", len(image_files))

            # Clean up temporary rotated files
            for temp_file in rotated_temp_files:
                try:
                    os.unlink(temp_file)
                except Exception:
                    pass

            return True, has_rotated_images
        except Exception as e:
            logger.error("Error converting images to PDF: %s", e)
            # Clean up any temporary files on error
            for temp_file in rotated_temp_files:
                try:
                    os.unlink(temp_file)
                except Exception:
                    pass
            return False, False

    def is_office_file(self, filename):
        """Check if file is an Office document based on extension."""
        if not OFFICE_SUPPORT:
            return False
        office_extensions = {'.doc', '.docx', '.xls', '.xlsx', '.ppt', '.pptx'}
        ext = os.path.splitext(filename.lower())[1]
        return ext in office_extensions

    def is_document_file(self, filename):
        """Check if file is a document (PDF, Office, or TXT) based on extension."""
        return filename.lower().endswith('.pdf') or self.is_office_file(filename) or self.is_txt_file(filename)

    def convert_office_to_pdf(self, office_file, output_pdf, timeout=60):
        """Convert Office document to PDF using LibreOffice."""
        if not OFFICE_SUPPORT:
            raise Exception("Office document support not available. Please install LibreOffice.")

        try:
            # Get the directory where the output PDF should be created
            output_dir = os.path.dirname(output_pdf)

            # LibreOffice command to convert to PDF
            cmd = [
                LIBREOFFICE_CMD,
                '--headless',
                '--convert-to', 'pdf',
                '--outdir', output_dir,
                office_file
            ]

            logger.info(f"Converting Office document to PDF: {' '.join(cmd)}")

            # Run conversion with timeout
            result = subprocess.run(
                cmd,
                capture_output=True,
                timeout=timeout,
                text=True
            )

            if result.returncode != 0:
                logger.error(f"LibreOffice conversion failed: {result.stderr}")
                return False, f"conversion failed: {result.stderr}"

            # LibreOffice creates a file with the same name but .pdf extension
            # in the output directory
            base_name = os.path.splitext(os.path.basename(office_file))[0]
            expected_pdf = os.path.join(output_dir, f"{base_name}.pdf")

            # If the expected PDF exists and is different from output_pdf, rename it
            if os.path.exists(expected_pdf) and expected_pdf != output_pdf:
                shutil.move(expected_pdf, output_pdf)

            if not os.path.exists(output_pdf):
                logger.error(f"Converted PDF not found: {output_pdf}")
                return False, "converted PDF not found"

            logger.info(f"Successfully converted to PDF: {output_pdf}")
            return True, None

        except subprocess.TimeoutExpired:
            logger.error(f"LibreOffice conversion timeout after {timeout} seconds")
            return False, f"conversion timeout after {timeout} seconds"
        except Exception as e:
            logger.error(f"Error converting Office document to PDF: {e}")
            return False, str(e)

    def is_txt_file(self, filename):
        """Check if file is a TXT file based on extension."""
        if not TXT_SUPPORT:
            return False
        return filename.lower().endswith('.txt')

    def convert_txt_to_pdf(self, txt_file, output_pdf, markdown=True, font_size=14):
        """Convert UTF-8 text to PDF, rendering Markdown by default."""
        if not TXT_SUPPORT:
            raise Exception("TXT support not available. Please install reportlab.")

        try:
            # Read the text file with UTF-8 encoding
            with open(txt_file, 'r', encoding='utf-8', errors='ignore') as f:
                text_content = f.read()

            width, height = A4

            # Try to register Chinese fonts (common system fonts)
            font_name = 'Helvetica'  # Default fallback
            # Try to find and register a Chinese font
            chinese_fonts = [
                '/usr/share/fonts/truetype/wqy/wqy-microhei.ttc',  # WenQuanYi Micro Hei (Linux)
                '/usr/share/fonts/truetype/droid/DroidSansFallbackFull.ttf',  # Droid (Linux)
                '/System/Library/Fonts/PingFang.ttc',  # PingFang (macOS)
                '/System/Library/Fonts/STHeiti Light.ttc',  # STHeiti (macOS)
                'C:\\Windows\\Fonts\\msyh.ttc',  # Microsoft YaHei (Windows)
                'C:\\Windows\\Fonts\\simsun.ttc',  # SimSun (Windows)
            ]

            for font_path in chinese_fonts:
                if os.path.exists(font_path):
                    try:
                        pdfmetrics.registerFont(TTFont('ChineseFont', font_path))
                        font_name = 'ChineseFont'
                        logger.info(f"Using Chinese font: {font_path}")
                        break
                    except Exception as e:
                        logger.warning(f"Failed to register font {font_path}: {e}")
                        continue

            if markdown:
                from markdown_pdf import render_markdown_pdf
                render_markdown_pdf(text_content, output_pdf, font_name, font_size=font_size)
                logger.info(f"Successfully converted Markdown to PDF: {output_pdf}")
                return True, None

            c = canvas.Canvas(output_pdf, pagesize=A4)

            # Set margins
            left_margin = 20 * mm
            right_margin = 20 * mm
            top_margin = 20 * mm
            bottom_margin = 20 * mm

            # Calculate usable width and height
            usable_width = width - left_margin - right_margin
            usable_height = height - top_margin - bottom_margin

            # Set font
            c.setFont(font_name, font_size)

            # Calculate line height
            line_height = font_size * 1.2

            # Split text into lines and wrap long lines
            lines = []
            for paragraph in text_content.split('\n'):
                if paragraph == '':
                    lines.append('')  # Preserve empty lines
                    continue

                current_line = ''
                for ch in paragraph:
                    candidate = current_line + ch
                    if current_line and c.stringWidth(candidate, font_name, font_size) > usable_width:
                        lines.append(current_line)
                        current_line = ch
                    else:
                        current_line = candidate

                lines.append(current_line)

            # Draw text on pages
            y_position = height - top_margin

            for line in lines:
                # Check if we need a new page
                if y_position < bottom_margin:
                    c.showPage()
                    c.setFont(font_name, font_size)
                    y_position = height - top_margin

                # Draw the line
                c.drawString(left_margin, y_position, line)
                y_position -= line_height

            # Save the PDF
            c.save()

            logger.info(f"Successfully converted TXT to PDF: {output_pdf}")
            return True, None

        except Exception as e:
            logger.error(f"Error converting TXT to PDF: {e}")
            return False, str(e)

    @gen.coroutine
    def post(self):
        if not self.request.files.get('file'):
            self.build_error("no file uploaded")
            return
        copies = 1

        #questi per ora stanno qui perche' non sso come implemtare la parte web
        media = "A4"
        color = False

        try:
            copies = int(self.get_argument('copies'))
            if copies < 1:
                copies = 1
        except Exception:
            pass
        if copies > self.cfg.max_pages:
            self.build_error('you have asked too many copies')
            return

        page_spec = self.get_argument('pages', default=None)
        if page_spec is not None:
            page_spec = page_spec.strip() or None

        double_param = self.get_argument('double_sided', default='true')
        double_str = str(double_param).strip().lower() if double_param is not None else 'true'
        if double_str in ('true', '1', 'yes', 'on'):
            double_sided = True
        elif double_str in ('false', '0', 'no', 'off'):
            double_sided = False
        else:
            self.build_error('invalid value for double_sided')
            return

        sides = "two-sided-long-edge" if double_sided else "one-sided"

        markdown_param = self.get_argument('markdown', default='true').strip().lower()
        if markdown_param in ('true', '1', 'yes', 'on'):
            markdown = True
        elif markdown_param in ('false', '0', 'no', 'off'):
            markdown = False
        else:
            self.build_error('invalid value for markdown')
            return

        # Get all uploaded files
        uploaded_files = self.request.files['file']

        # Check if all files are images or documents (PDF/Office)
        all_images = all(self.is_image_file(f['filename']) for f in uploaded_files)
        all_documents = all(self.is_document_file(f['filename']) for f in uploaded_files)

        # Count file types
        has_images = any(self.is_image_file(f['filename']) for f in uploaded_files)
        has_documents = any(self.is_document_file(f['filename']) for f in uploaded_files)

        # Check for mixed types or unsupported files
        if not all_images and not all_documents:
            # Check for mixed types
            if has_images and has_documents:
                self.build_error("cannot mix images and documents in one upload")
                return

            # Check for unsupported file types
            for f in uploaded_files:
                if not self.is_image_file(f['filename']) and not self.is_document_file(f['filename']):
                    self.build_error(f"unsupported file type: {f['filename']}")
                    return

        if not os.path.isdir(self.cfg.queue_dir):
            os.makedirs(self.cfg.queue_dir)
        now = time.strftime('%Y%m%d%H%M%S')
        unique_id = str(uuid.uuid4())[:8]  # Use first 8 chars of UUID for shorter filenames

        # Branch 1: Handle images - convert to PDF
        has_rotated_images = False
        if all_images:
            if len(uploaded_files) > 1:
                # Multiple images - combine into single PDF
                temp_image_files = []
                try:
                    for idx, fileinfo in enumerate(uploaded_files):
                        temp_fname = os.path.join(self.cfg.queue_dir, f'temp_{unique_id}_{idx}_{fileinfo["filename"]}')
                        with open(temp_fname, 'wb') as fd:
                            fd.write(fileinfo['body'])
                        temp_image_files.append(temp_fname)

                    # Convert images to PDF
                    fname = f'{now}_{unique_id}.pdf'
                    pname = os.path.join(self.cfg.queue_dir, fname)
                    success, has_rotated_images = self.convert_images_to_pdf(temp_image_files, pname)
                    if not success:
                        self.build_error("failed to convert images to PDF")
                        return

                    webFname = f"{len(uploaded_files)} images combined"
                    extension = '.pdf'
                finally:
                    # Clean up temporary image files
                    for temp_file in temp_image_files:
                        try:
                            os.unlink(temp_file)
                        except Exception:
                            pass
            else:
                # Single image - convert to PDF
                fileinfo = uploaded_files[0]
                temp_fname = os.path.join(self.cfg.queue_dir, f'temp_{unique_id}_{fileinfo["filename"]}')
                try:
                    with open(temp_fname, 'wb') as fd:
                        fd.write(fileinfo['body'])

                    fname = f'{now}_{unique_id}.pdf'
                    pname = os.path.join(self.cfg.queue_dir, fname)
                    success, has_rotated_images = self.convert_images_to_pdf([temp_fname], pname)
                    if not success:
                        self.build_error("failed to convert image to PDF")
                        return

                    webFname = fileinfo['filename']
                    extension = '.pdf'
                finally:
                    try:
                        os.unlink(temp_fname)
                    except Exception:
                        pass

        # Branch 2: Handle documents (PDF or Office)
        elif all_documents:
            if len(uploaded_files) > 1:
                # Multiple documents not supported
                self.build_error("multiple document files not supported, please upload one document or multiple images")
                return

            fileinfo = uploaded_files[0]
            webFname = fileinfo['filename']

            # Check if it's an Office document that needs conversion
            if self.is_office_file(webFname):
                # Office document - convert to PDF
                temp_office_fname = os.path.join(self.cfg.queue_dir, f'temp_{unique_id}_{fileinfo["filename"]}')
                try:
                    with open(temp_office_fname, 'wb') as fd:
                        fd.write(fileinfo['body'])

                    # Convert to PDF
                    fname = f'{now}_{unique_id}.pdf'
                    pname = os.path.join(self.cfg.queue_dir, fname)

                    success, error_msg = self.convert_office_to_pdf(temp_office_fname, pname)
                    if not success:
                        self.build_error(f"failed to convert Office document to PDF: {error_msg}")
                        return

                    extension = '.pdf'
                finally:
                    # Clean up temporary Office file
                    try:
                        os.unlink(temp_office_fname)
                    except Exception:
                        pass
            elif self.is_txt_file(webFname):
                # TXT file - convert to PDF
                font_size_value = self.get_argument('text_font_size', default='14').strip()
                try:
                    text_font_size = int(font_size_value)
                except ValueError:
                    self.build_error('text font size must be an integer between 6 and 24')
                    return
                if not 6 <= text_font_size <= 24:
                    self.build_error('text font size must be an integer between 6 and 24')
                    return

                temp_txt_fname = os.path.join(self.cfg.queue_dir, f'temp_{unique_id}_{fileinfo["filename"]}')
                try:
                    with open(temp_txt_fname, 'wb') as fd:
                        fd.write(fileinfo['body'])

                    # Convert to PDF
                    fname = f'{now}_{unique_id}.pdf'
                    pname = os.path.join(self.cfg.queue_dir, fname)

                    success, error_msg = self.convert_txt_to_pdf(
                        temp_txt_fname, pname, markdown=markdown, font_size=text_font_size,
                    )
                    if not success:
                        self.build_error(f"failed to convert TXT to PDF: {error_msg}")
                        return

                    extension = '.pdf'
                finally:
                    # Clean up temporary TXT file
                    try:
                        os.unlink(temp_txt_fname)
                    except Exception:
                        pass
            else:
                # PDF file - use directly
                extension = ''
                try:
                    extension = os.path.splitext(webFname)[1]
                except Exception:
                    pass
                fname = f'{now}_{unique_id}{extension}'
                pname = os.path.join(self.cfg.queue_dir, fname)
                try:
                    with open(pname, 'wb') as fd:
                        fd.write(fileinfo['body'])
                except Exception as e:
                    self.build_error("error writing file %s: %s" % (pname, e))
                    return

        else:
            # Should not reach here due to earlier validation
            self.build_error("unsupported file type")
            return

        #questo l'ho aggiuto io. ho qualche dubbio su dove settare la variabile config
        config = configparser.ConfigParser()
        config['print'] = {}
        printconf = config['print']
        printconf['name'] = '%s' % webFname
        printconf['date'] = '%s' % now
        printconf['copies'] = '%d' % copies
        printconf['sides'] = '%s' % sides
        printconf['media'] = '%s' % media
        printconf['color'] = '%s' % color
        printconf['double_sided'] = 'true' if double_sided else 'false'
        printconf['has_rotated_images'] = 'true' if has_rotated_images else 'false'

        failure = False
        if self.cfg.check_pdf_pages or self.cfg.pdf_only:
            try:
                p = subprocess.Popen(['pdfinfo', pname], stdout=subprocess.PIPE)
                out, _ = p.communicate()
                if p.returncode != 0 and self.cfg.pdf_only:
                    self.build_error('the uploaded file does not seem to be a PDF')
                    failure = True
                out = out.decode('utf-8', errors='ignore')
                pages = int(re_pages.findall(out)[0])
                requested_pages = pages * copies
                if self.cfg.check_pdf_pages and not failure and requested_pages > self.cfg.max_pages:
                    self.build_error(
                        f'too many pages to print ({requested_pages}; limit: {self.cfg.max_pages})'
                    )
                    failure = True
            except Exception:
                if not failure:
                    self.build_error('unable to get PDF information')
                    failure = True
                pass
        if failure:
            for fn in glob.glob(pname + '*'):
                try:
                    os.unlink(fn)
                except Exception:
                    pass
            return

        # Get total pages from PDF before printing (in case file gets archived)
        total_pages = 0
        try:
            p = subprocess.Popen(['pdfinfo', pname], stdout=subprocess.PIPE)
            out, _ = p.communicate()
            if p.returncode == 0:
                out = out.decode('utf-8', errors='ignore')
                pages_match = re_pages.findall(out)
                if pages_match:
                    total_pages = int(pages_match[0])
        except Exception:
            pass

        normalized_pages = None
        if page_spec is not None:
            try:
                normalized_pages = normalize_page_ranges(page_spec, total_pages)
            except ValueError as exc:
                self.build_error(str(exc))
                for fn in glob.glob(pname + '*'):
                    try:
                        os.unlink(fn)
                    except Exception:
                        pass
                return

        if total_pages > 0:
            printconf['total_pages'] = '%d' % total_pages
        if normalized_pages:
            printconf['page_ranges'] = normalized_pages
        else:
            printconf.pop('page_ranges', None)
        try:
            with open(pname + '.info', 'w') as configfile:
                config.write(configfile)
        except Exception:
            pass

        # Upload and print directly
        self.print_file(pname, page_ranges=normalized_pages)

        # Build success response with details
        total_images = len(uploaded_files) if all_images else 0
        original_format = None

        # Determine original format for Office documents and TXT files (non-PDF documents)
        if all_documents and (self.is_office_file(webFname) or self.is_txt_file(webFname)):
            original_format = os.path.splitext(webFname)[1].lower().lstrip('.')

        response = {"error": False, "message": "file sent to printer"}
        if total_images > 0 or total_pages > 0 or original_format or normalized_pages or double_sided is not None:
            response["details"] = {}
            if total_images > 0:
                response["details"]["total_images"] = total_images
            if original_format:
                response["details"]["original_format"] = original_format
            if total_pages > 0:
                response["details"]["total_pages"] = total_pages
            if normalized_pages:
                response["details"]["page_ranges"] = normalized_pages
            response["details"]["double_sided"] = double_sided

        self.write(response)


class UrlPreviewHandler(BaseHandler):
    """Return an A4 PDF without creating a print job."""
    log_request_body = False

    async def post(self):
        self.set_header('Cache-Control', 'no-store')
        content_type = self.request.headers.get('Content-Type', '').partition(';')[0]
        if content_type.strip().lower() != 'application/json':
            self.build_error('请以 JSON 格式提交网址。', status=415)
            return
        if len(self.request.body) > 16384:
            self.build_error('网址请求过长。', status=413)
            return
        try:
            body = self.clean_body
            url = validate_preview_url(body.get('url') if isinstance(body, dict) else None)
        except ValueError:
            self.build_error('请输入有效的公网 HTTP 或 HTTPS 网址，且网址不能包含登录凭据。')
            return
        include_images = body.get('include_images', True)
        if not isinstance(include_images, bool):
            self.build_error('打印网页图片选项必须是布尔值。')
            return
        reader_mode = body.get('reader_mode', True)
        if not isinstance(reader_mode, bool):
            self.build_error('阅读模式选项必须是布尔值。')
            return

        if self.capacity.locked():
            self.build_error('网页预览繁忙，请稍后重试。', status=429)
            return
        try:
            async with self.capacity:
                pdf = await self.render(url, include_images=include_images, reader_mode=reader_mode)
        except UrlPreviewError as exc:
            self.build_error(str(exc), status=exc.status)
            return

        self.set_header('Content-Type', 'application/pdf')
        self.set_header('X-Content-Type-Options', 'nosniff')
        self.write(pdf)


class TemplateHandler(BaseHandler):
    """Handler for the template files in the / path."""
    @gen.coroutine
    def get(self, *args, **kwargs):
        """Get a template file."""
        page = 'index.html'
        if args and args[0]:
            page = args[0].strip('/')
        arguments = self.arguments
        arguments['max_pages'] = self.cfg.max_pages
        self.render(page, **arguments)


def serve(config_path=None):
    """Read YAML configuration and start the server."""
    cfg = load_config(config_path)

    if cfg.debug:
        logger.setLevel(logging.DEBUG)

    # Check for LibreOffice availability
    check_libreoffice()

    ssl_options = {}
    if cfg.ssl_key and cfg.ssl_cert and \
            os.path.isfile(cfg.ssl_key) and os.path.isfile(cfg.ssl_cert):
        ssl_options = dict(certfile=cfg.ssl_cert, keyfile=cfg.ssl_key)

    init_params = dict(listen_port=cfg.port, logger=logger, ssl_options=ssl_options, cfg=cfg)

    _upload_path = r'upload/?'
    preview_params = dict(init_params, render=render_url_pdf, capacity=asyncio.Semaphore(2))
    application = tornado.web.Application([
            (r'/api/%s' % _upload_path, UploadHandler, init_params),
            (r'/api/v%s/%s' % (API_VERSION, _upload_path), UploadHandler, init_params),
            (r'/api/url-preview/?', UrlPreviewHandler, preview_params),
            (r'/api/v%s/url-preview/?' % API_VERSION, UrlPreviewHandler, preview_params),
            (r'/?(.*)', TemplateHandler, init_params),
        ],
        static_path=os.path.join(os.path.dirname(__file__), 'dist/static'),
        template_path=os.path.join(os.path.dirname(__file__), 'dist/'),
        debug=cfg.debug)
    http_server = tornado.httpserver.HTTPServer(application, ssl_options=ssl_options or None)
    logger.info('Start serving on %s://%s:%d', 'https' if ssl_options else 'http',
                                                 cfg.address if cfg.address else '127.0.0.1',
                                                 cfg.port)
    http_server.listen(cfg.port, cfg.address)
    try:
        IOLoop.instance().start()
    except (KeyboardInterrupt, SystemExit):
        pass


if __name__ == '__main__':
    serve()
