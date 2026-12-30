# HTTPrint

A very simple web interface to upload and print files.


## Install and run

Dependencies:
* Python 3.10 or newer
* System tools for printing/conversion:
  * `lp`/CUPS client (`cups-client`)
  * `pdfinfo` (`poppler-utils`)
  * LibreOffice filters (`libreoffice-writer libreoffice-calc libreoffice-impress` or the `libreoffice` meta package)
  * Optional but useful: `fonts-noto-cjk` for中文字体、`unoconv` (alternative UNO bridge)
* Python libs: see `requirements.txt` (includes `reportlab` for TXT→PDF, `Pillow`/`img2pdf` for图片)

On Debian/Ubuntu:
```bash
sudo apt-get update
sudo apt-get install -y libreoffice libreoffice-writer libreoffice-calc libreoffice-impress \
  poppler-utils cups-client fonts-noto-cjk unoconv
```

Recommended (virtualenv):
```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python -m playwright install --no-shell chromium
```

Configure the service editing `config.yaml` (or another file pointed by the
`HTTPRINT_CONFIG` environment variable), then run:
```bash
./httprint.py
```

Now you can **point your browser to [http://localhost:7777/](http://localhost:7777/)**

You can also **run the server in https**, putting in the *ssl* directory two files named *httprint_key.pem* and *httprint_cert.pem*

### Configuration

All runtime settings now live in YAML. The default file is `config.yaml` in the
repository root; set `HTTPRINT_CONFIG` to override the location. Example:

```yaml
port: 7777
queue_dir: queue
archive: true
print_cmd: "lp -n %(copies)s -o sides=%(sides)s -o media=%(media)s"
ip_whitelist:
  - 127.0.0.1/32
  - 192.168.5.0/24
auth_username: printer
auth_password: s3cret
```

Clients whose IP falls inside an entry listed in `ip_whitelist` bypass Basic
authentication. Everyone else must authenticate with the configured
`auth_username`/`auth_password` pair.

Default values (override them in the YAML file):

* **print_with_code** is true, and the uploaded files are just scheduled for priting. To actually print them, you should supply the generated code, for example: `curl -X POST http://localhost:7777/api/print/1234`
* **max_pages** defaults to 10. With `check_pdf_pages` enabled, this caps the PDF page count multiplied by the number of copies, including PDFs generated from TEXT.
* **pdf_only** is true, meaning that only PDF files are allowed
* **check_pdf_pages** is true, and the number of pages of a PDF are taken into consideration, calculating the maximum number of pages to print

See `config.yaml` for the complete list of switches and their defaults.

The bundled systemd unit reads `/etc/httprint/config.yaml` by default. If
`HTTPRINT_CONFIG` is set in `/etc/httprint/httprint.env`, edit the file it
points to. Restart `httprint.service` after editing the active configuration.

Once a document is queued, it can be made persistent creating an empty file *code-docname.pdf.keep* in the *queue* directory.

### TEXT and Markdown printing

在 TEXT 标签中选择 **生成 PDF 预览**，可以在线查看或下载带有「当前页 / 总页数」页脚的 A4 PDF。生成预览后，**打印**会使用同一份 PDF。修改正文、Markdown 排版或字号后，可重新生成预览。原文仍可通过 **下载 TXT** 保存。

TEXT mode renders Markdown by default. Uncheck **Markdown 排版** to print the
original text. TXT uploads accept `markdown=true` (default) or `markdown=false`.
Headings, emphasis, lists, quotes, fenced code and tables are supported.
Images print their descriptions; raw HTML prints as text, and remote resources
are not loaded. Install the updated requirements before restarting the service.
Markdown parsing uses [Mistune](https://mistune.lepture.com/en/latest/guide.html).

启用 **Markdown 排版**后，`mermaid` 代码块中的时序图、流程图和状态图等会按比例嵌入 A4 PDF。图表使用随项目附带的 Mermaid 和已安装的 Chromium 离线渲染。遇到语法错误或浏览器不可用时，PDF 会保留图表源码并给出提示。

```mermaid
sequenceDiagram
    participant A as 客户端
    participant B as 服务端
    A->>B: 请求数据
    B-->>A: 返回结果
```

### URL 打印

在网页的 **URL** 模式输入公网 HTTP(S) 地址，点击 **生成预览**。预览的 A4 纵向 PDF 在每页底部标有「当前页 / 总页数」，也可以在新标签页打开。确认后设置打印份数、页码和单双面，再点击 **开始打印**。打印使用刚才预览的 PDF，网页只在生成预览时加载。

**阅读模式** 默认勾选。它用 [Mozilla Readability 0.6.0](https://github.com/mozilla/readability/tree/0.6.0) 提取文章标题和正文，并按适合打印的单栏版式排版。提取不到正文时使用原网页布局，也可取消勾选后重新生成原布局预览。API 的 `reader_mode` 字段接受 JSON 布尔值，省略时为 `true`。

**打印网页图片** 默认勾选。取消勾选并重新生成预览后，PDF 会省去网页中的 HTML `<img>` 元素。API 的 `include_images` 字段接受 JSON 布尔值，省略时为 `true`。

URL 打印默认启用，Chromium 使用服务器的网络加载网页。按上面的安装步骤安装依赖，并使用运行 HTTPrint 的账号安装 Chromium。Debian/Ubuntu 缺少浏览器系统库时，由管理员运行 `python -m playwright install-deps chromium`。

单个服务进程最多同时生成两份预览，每次转换限时 30 秒。打印受已有的页数和份数限制。网页使用服务器的浏览器会话，无法继承用户浏览器中的登录状态。

### Partial printing options

Uploads (including the web UI) may specify optional fields:

* `pages` — comma-separated page numbers and ranges (for example `1-3,5`). The
  value is validated against the PDF page count and translated to
  `-o page-ranges=...`; leaving it blank prints the entire document.
* `double_sided` — defaults to `true`. Set to `false` to force single-sided
  printing (mapped to `-o sides=one-sided`).

### Running with systemd

1. Create a dedicated user and deployment directory:
   ```bash
   sudo useradd --system --home /opt/httprint --shell /usr/sbin/nologin httprint
   sudo mkdir -p /opt/httprint
   sudo chown httprint:httprint /opt/httprint
   ```
2. Deploy the application (for example via git) into `/opt/httprint`, set up the virtualenv, and copy `config.example.yaml` to `/etc/httprint/config.yaml` editing credentials and paths as needed.
3. Install the service unit and optional environment overrides:
   ```bash
   sudo cp systemd/httprint.service /etc/systemd/system/httprint.service
   sudo mkdir -p /etc/httprint
   sudo cp systemd/httprint.env.example /etc/httprint/httprint.env
   ```
   Adjust `/etc/httprint/httprint.env` to point `APP_ROOT`, `PYTHON_BIN`, and `HTTPRINT_CONFIG` to the right locations.
4. Reload systemd and enable the service:
   ```bash
   sudo systemctl daemon-reload
   sudo systemctl enable --now httprint.service
   ```
5. Check status and logs:
   ```bash
   sudo systemctl status httprint.service
   journalctl -u httprint.service -f
   ```

## Development & Tests

Install dev deps and run tests (pytest):
```bash
pip install -r requirements-dev.txt
pytest -q
```

CI runs on GitHub Actions for Python 3.10–3.12 and executes the same pytest command.


# License and copyright

Copyright 2019 Davide Alberani <da@mimante.net>

Licensed under the Apache License, Version 2.0 (the "License");
you may not use this file except in compliance with the License.
You may obtain a copy of the License at http://www.apache.org/licenses/LICENSE-2.0

Unless required by applicable law or agreed to in writing, software
distributed under the License is distributed on an "AS IS" BASIS,
WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
See the License for the specific language governing permissions and
limitations under the License.
