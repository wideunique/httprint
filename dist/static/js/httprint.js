// HTTPrint - Modern file upload interface
// Supports images and documents (PDF, Office)

(function() {
    'use strict';

    // State management
    const state = {
        selectedType: null,
        files: [],
        isUploading: false,
        previewRequest: null,
        previewUrl: null,
        previewPdf: null
    };

    // File type configurations
    const fileTypes = {
        images: {
            accept: '.jpg,.jpeg,.png,.gif,.bmp,.tiff',
            multiple: true,
            icon: '🖼️',
            hint: '支持的格式：JPG, PNG, GIF, BMP, TIFF（可上传多张，自动合并为 PDF）'
        },
        documents: {
            accept: '.pdf,.doc,.docx,.xls,.xlsx,.ppt,.pptx,.txt',
            multiple: false,
            icon: '📄',
            hint: '支持的格式：PDF, Word, Excel, PowerPoint, TXT（只能上传一个文件）'
        },
        text: {
            accept: '.txt',
            multiple: false,
            icon: '📝',
            hint: '',
            isText: true
        },
        url: {
            accept: '.pdf',
            multiple: false,
            hint: ''
        }
    };

    // DOM elements
    let elements = {};
    let currentDownloadUrl = null;

    // Initialize
    function init() {
        console.log('HTTPrint: Initializing...');

        // Get DOM elements
        elements = {
            fileTypeButtons: document.querySelectorAll('.file-type-btn'),
            uploadArea: document.getElementById('upload-area'),
            fileInput: document.getElementById('file-input'),
            uploadHint: document.getElementById('upload-hint'),
            imagePreviewGrid: document.getElementById('image-preview-grid'),
            fileInfoDisplay: document.getElementById('file-info-display'),
            fileIcon: document.getElementById('file-icon'),
            fileName: document.getElementById('file-name'),
            fileMeta: document.getElementById('file-meta'),
            removeFileBtn: document.getElementById('remove-file-btn'),
            downloadFileBtn: document.getElementById('download-file-btn'),
            uploadProgress: document.getElementById('upload-progress'),
            progressBar: document.getElementById('progress-bar'),
            copiesGroup: document.getElementById('copies-group'),
            copiesInput: document.getElementById('copies'),
            pagesGroup: document.getElementById('pages-group'),
            pagesInput: document.getElementById('pages'),
            doubleSidedGroup: document.getElementById('double-sided-group'),
            doubleSidedInput: document.getElementById('double-sided'),
            actionButtons: document.getElementById('action-buttons'),
            printBtn: document.getElementById('print-btn'),
            printBtnText: document.getElementById('print-btn-text'),
            printSpinner: document.getElementById('print-spinner'),
            clearBtn: document.getElementById('clear-btn'),
            infoAlert: document.getElementById('info-alert'),
            textInputGroup: document.getElementById('text-input-group'),
            textInput: document.getElementById('text-input'),
            markdownInput: document.getElementById('markdown'),
            textFontSizeInput: document.getElementById('text-font-size'),
            textPreviewBtn: document.getElementById('text-preview-btn'),
            urlPrint: document.getElementById('url-print'),
            urlForm: document.getElementById('url-preview-form'),
            urlInput: document.getElementById('url-input'),
            urlReaderMode: document.getElementById('url-reader-mode'),
            urlIncludeImages: document.getElementById('url-include-images'),
            urlPreviewBtn: document.getElementById('url-preview-btn'),
            previewStatus: document.getElementById('pdf-preview-status'),
            preview: document.getElementById('pdf-preview'),
            previewFrame: document.getElementById('pdf-preview-frame'),
            previewLink: document.getElementById('pdf-preview-link'),
            pdfDownloadLink: document.getElementById('pdf-download-link')
        };

        // Bind events
        bindEvents();

        // Auto-select "images" file type by default (skip clearing files since there are none initially)
        console.log('HTTPrint: Auto-selecting "images" file type...');
        selectFileType('images', true);
        console.log('HTTPrint: Initialization complete. Upload area should be visible.');
    }

    // Bind all event listeners
    function bindEvents() {
        // File type selection
        elements.fileTypeButtons.forEach(btn => {
            btn.addEventListener('click', () => selectFileType(btn.dataset.type));
        });

        // Upload area click
        elements.uploadArea.addEventListener('click', () => elements.fileInput.click());

        // File input change
        elements.fileInput.addEventListener('change', handleFileSelect);

        // Drag and drop
        elements.uploadArea.addEventListener('dragover', handleDragOver);
        elements.uploadArea.addEventListener('dragleave', handleDragLeave);
        elements.uploadArea.addEventListener('drop', handleDrop);

        // Remove file button
        elements.removeFileBtn.addEventListener('click', clearFiles);

        // Download button
        if (elements.downloadFileBtn) {
            elements.downloadFileBtn.addEventListener('click', triggerDownload);
        }

        // Print button
        elements.printBtn.addEventListener('click', uploadFiles);

        // Clear button
        elements.clearBtn.addEventListener('click', clearFiles);

        elements.urlForm.addEventListener('submit', generateUrlPreview);
        elements.urlInput.addEventListener('input', invalidateUrlPreview);
        elements.urlReaderMode.addEventListener('change', invalidateUrlPreview);
        elements.urlIncludeImages.addEventListener('change', invalidateUrlPreview);

        elements.textPreviewBtn.addEventListener('click', generateTextPreview);
        elements.textInput.addEventListener('input', handleTextInput);
        elements.markdownInput.addEventListener('change', invalidateTextPreview);
        elements.textFontSizeInput.addEventListener('change', invalidateTextPreview);
    }

    // Select file type
    function selectFileType(type, skipClear = false) {
        if (state.isUploading) {
            return;
        }
        console.log('HTTPrint: selectFileType called with type:', type, 'skipClear:', skipClear);

        state.selectedType = type;
        const config = fileTypes[type];
        const isText = !!config.isText;

        // Update UI
        elements.fileTypeButtons.forEach(btn => {
            const isActive = btn.dataset.type === type;
            btn.classList.toggle('active', isActive);
            console.log('HTTPrint: Button', btn.dataset.type, 'active:', isActive);
        });

        // Configure file input
        elements.fileInput.accept = config.accept;
        elements.fileInput.multiple = config.multiple;

        // Update upload hint
        elements.uploadHint.textContent = config.hint;

        // Toggle upload/text areas
        elements.uploadArea.style.display = isText || type === 'url' ? 'none' : 'block';
        if (elements.textInputGroup) {
            elements.textInputGroup.style.display = isText ? 'block' : 'none';
        }
        elements.infoAlert.style.display = 'none';
        console.log('HTTPrint: Upload/Text area prepared, info alert hidden');

        // Clear previous files (skip during initial auto-selection)
        if (!skipClear) {
            clearFiles();
        }

        if (isText) {
            if (elements.textInput) {
                elements.textInput.focus();
            }
            // Re-evaluate existing text content
            handleTextInput();
        }
        if (type === 'url') {
            elements.urlInput.focus();
        }
    }

    function generateUrlPreview(event) {
        event.preventDefault();
        generatePdfPreview('/api/url-preview', {
            url: elements.urlInput.value.trim(),
            reader_mode: elements.urlReaderMode.checked,
            include_images: elements.urlIncludeImages.checked
        }, 'webpage.pdf');
    }

    function generateTextPreview() {
        if (!elements.textInput.value.trim()) {
            return;
        }
        generatePdfPreview('/api/text-preview', {
            text: elements.textInput.value,
            markdown: elements.markdownInput.checked,
            font_size: Number(elements.textFontSizeInput.value)
        }, 'text.pdf');
    }

    async function generatePdfPreview(endpoint, options, filename) {
        if (state.isUploading || state.previewRequest) {
            return;
        }
        const isText = state.selectedType === 'text';
        if (isText) {
            invalidateTextPreview();
        } else {
            invalidateUrlPreview();
        }

        const request = new AbortController();
        state.previewRequest = request;
        updatePreviewControls();
        setPreviewStatus(isText ? '正在生成文本 PDF…' : '正在加载网页并生成 PDF…');
        const failureMessage = isText ? '无法生成文本 PDF。' : '无法生成网页预览。';

        try {
            const response = await fetch(endpoint, {
                method: 'POST',
                headers: {'Content-Type': 'application/json'},
                body: JSON.stringify(options),
                signal: request.signal
            });
            if (!response.ok) {
                const error = await response.json().catch(() => ({}));
                throw new Error(error.message || failureMessage);
            }
            const blob = await response.blob();
            if (state.previewRequest !== request) {
                return;
            }
            const pdf = new File([blob], filename, {type: 'application/pdf'});
            state.previewPdf = pdf;
            state.previewUrl = URL.createObjectURL(pdf);
            elements.previewFrame.src = state.previewUrl;
            elements.previewLink.href = state.previewUrl;
            elements.pdfDownloadLink.href = state.previewUrl;
            elements.pdfDownloadLink.download = filename;
            elements.pdfDownloadLink.hidden = !isText;
            elements.preview.hidden = false;
            setPreviewStatus('');
            if (!isText) {
                addFiles([pdf]);
            }
        } catch (error) {
            if (state.previewRequest === request) {
                setPreviewStatus(error.message || failureMessage);
            }
        } finally {
            if (state.previewRequest === request) {
                state.previewRequest = null;
                updatePreviewControls();
            }
        }
    }

    function invalidateUrlPreview() {
        clearPdfPreview();
        state.files = [];
        updateUI();
    }

    function invalidateTextPreview() {
        clearPdfPreview();
        updatePreviewControls();
    }

    function clearPdfPreview() {
        if (state.previewRequest) {
            state.previewRequest.abort();
            state.previewRequest = null;
        }
        if (state.previewUrl) {
            elements.previewFrame.removeAttribute('src');
            elements.previewLink.removeAttribute('href');
            elements.pdfDownloadLink.removeAttribute('href');
            URL.revokeObjectURL(state.previewUrl);
            state.previewUrl = null;
        }
        state.previewPdf = null;
        elements.preview.hidden = true;
        setPreviewStatus('');
    }

    function setPreviewStatus(message) {
        elements.previewStatus.textContent = message;
        elements.previewStatus.hidden = !message;
    }

    function updatePreviewControls() {
        const busy = state.isUploading || Boolean(state.previewRequest);
        elements.urlPreviewBtn.disabled = busy;
        elements.textPreviewBtn.disabled = busy || !state.files.length;
        elements.printBtn.disabled = busy || !state.files.length;
    }

    // Handle file selection
    function handleFileSelect(e) {
        const files = Array.from(e.target.files);
        if (files.length > 0) {
            addFiles(files);
        }
    }

    // Handle drag over
    function handleDragOver(e) {
        e.preventDefault();
        e.stopPropagation();
        elements.uploadArea.classList.add('dragover');
    }

    // Handle drag leave
    function handleDragLeave(e) {
        e.preventDefault();
        e.stopPropagation();
        elements.uploadArea.classList.remove('dragover');
    }

    // Handle drop
    function handleDrop(e) {
        e.preventDefault();
        e.stopPropagation();
        elements.uploadArea.classList.remove('dragover');

        const files = Array.from(e.dataTransfer.files);
        if (files.length > 0) {
            // Validate file types
            const config = fileTypes[state.selectedType];
            const acceptedExtensions = config.accept.split(',').map(ext => ext.trim());

            const validFiles = files.filter(file => {
                const ext = '.' + file.name.split('.').pop().toLowerCase();
                return acceptedExtensions.includes(ext);
            });

            if (validFiles.length !== files.length) {
                showToast('部分文件格式不支持，已自动过滤', 'warning');
            }

            if (validFiles.length > 0) {
                addFiles(validFiles);
            }
        }
    }

    // Handle text input to generate a TXT file
    function handleTextInput() {
        if (state.selectedType !== 'text') {
            return;
        }

        clearPdfPreview();
        const content = elements.textInput.value;
        if (!content.trim()) {
            state.files = [];
            updateUI();
            return;
        }

        const blob = new Blob([content], { type: 'text/plain;charset=utf-8' });
        const filename = 'text.txt';
        let file;

        if (typeof File === 'function') {
            file = new File([blob], filename, { type: 'text/plain' });
        } else {
            blob.name = filename;
            file = blob;
        }

        state.files = [file];
        updateUI();
    }

    // Add files to state
    function addFiles(files) {
        const config = fileTypes[state.selectedType];

        if (!config.multiple && files.length > 1) {
            showToast('此文件类型只支持单个文件上传', 'error');
            return;
        }

        if (!config.multiple) {
            state.files = [files[0]];
        } else {
            state.files = state.files.concat(files);
        }

        updateUI();
    }

    // Update UI based on current state
    function updateUI() {
        const isText = state.selectedType === 'text';
        const isUrl = state.selectedType === 'url';
        elements.urlPrint.hidden = !isUrl;
        updatePreviewControls();

        // Keep text input visibility in sync with selection
        if (elements.textInputGroup) {
            elements.textInputGroup.style.display = isText ? 'block' : 'none';
        }

        if (state.files.length === 0) {
            // No files selected
            elements.uploadArea.style.display = isText || isUrl ? 'none' : 'block';
            elements.imagePreviewGrid.style.display = 'none';
            elements.fileInfoDisplay.style.display = 'none';
            elements.copiesGroup.style.display = 'none';
            elements.pagesGroup.style.display = 'none';
            elements.doubleSidedGroup.style.display = 'none';
            elements.actionButtons.style.display = 'none';
            return;
        }

        // Hide upload area
        elements.uploadArea.style.display = 'none';

        // Show appropriate UI based on file type
        if (state.selectedType === 'images' && state.files.length > 1) {
            // Multiple images - show grid
            renderImageGrid();
            elements.imagePreviewGrid.style.display = 'grid';
            elements.fileInfoDisplay.style.display = 'none';
            if (elements.downloadFileBtn) {
                elements.downloadFileBtn.style.display = 'none';
            }
        } else {
            // Single file - show info display
            renderFileInfo();
            elements.imagePreviewGrid.style.display = 'none';
            elements.fileInfoDisplay.style.display = 'block';
        }

        // Show copies and action buttons
        elements.copiesGroup.style.display = 'block';
        elements.pagesGroup.style.display = 'block';
        elements.doubleSidedGroup.style.display = 'block';
        elements.actionButtons.style.display = 'flex';
    }

    // Render image grid for multiple images
    function renderImageGrid() {
        elements.imagePreviewGrid.innerHTML = '';

        state.files.forEach((file, index) => {
            const item = document.createElement('div');
            item.className = 'image-preview-item';
            item.dataset.index = index;

            // Create image preview
            const img = document.createElement('img');
            const reader = new FileReader();
            reader.onload = (e) => {
                img.src = e.target.result;
            };
            reader.readAsDataURL(file);

            // Create info section
            const info = document.createElement('div');
            info.className = 'info';

            const filename = document.createElement('div');
            filename.className = 'filename';
            filename.textContent = file.name;
            filename.title = file.name;

            const filesize = document.createElement('div');
            filesize.className = 'filesize';
            filesize.textContent = formatFileSize(file.size);

            info.appendChild(filename);
            info.appendChild(filesize);

            // Create remove button
            const removeBtn = document.createElement('button');
            removeBtn.className = 'remove-btn';
            removeBtn.innerHTML = '×';
            removeBtn.onclick = (e) => {
                e.stopPropagation();
                removeFile(index);
            };

            // Create order badge
            const orderBadge = document.createElement('div');
            orderBadge.className = 'order-badge';
            orderBadge.textContent = index + 1;

            item.appendChild(img);
            item.appendChild(info);
            item.appendChild(removeBtn);
            item.appendChild(orderBadge);

            elements.imagePreviewGrid.appendChild(item);
        });

        // Initialize Sortable for drag and drop reordering
        if (window.Sortable) {
            new Sortable(elements.imagePreviewGrid, {
                animation: 150,
                ghostClass: 'sortable-ghost',
                onEnd: function(evt) {
                    // Reorder files array
                    const item = state.files.splice(evt.oldIndex, 1)[0];
                    state.files.splice(evt.newIndex, 0, item);
                    updateUI();
                }
            });
        }
    }

    // Render file info for single file
    function renderFileInfo() {
        const file = state.files[0];
        const ext = file.name.split('.').pop().toLowerCase();

        // Set icon based on file type
        let icon = '📄';
        if (['jpg', 'jpeg', 'png', 'gif', 'bmp', 'tiff'].includes(ext)) {
            icon = '🖼️';
        } else if (['doc', 'docx'].includes(ext)) {
            icon = '📝';
        } else if (['xls', 'xlsx'].includes(ext)) {
            icon = '📊';
        } else if (['ppt', 'pptx'].includes(ext)) {
            icon = '📽️';
        } else if (['txt'].includes(ext)) {
            icon = '📄';
        }

        elements.fileIcon.textContent = icon;
        elements.fileName.textContent = file.name;
        elements.fileMeta.textContent = `大小: ${formatFileSize(file.size)}`;

        // Toggle download button for generated text
        if (state.selectedType === 'text' && elements.downloadFileBtn) {
            updateDownloadLink(file);
            elements.downloadFileBtn.style.display = 'inline-block';
        } else if (elements.downloadFileBtn) {
            elements.downloadFileBtn.style.display = 'none';
            clearDownloadLink();
        }
    }

    // Remove file by index
    function removeFile(index) {
        state.files.splice(index, 1);
        updateUI();
    }

    // Clear all files
    function clearFiles() {
        clearDownloadLink();
        clearPdfPreview();
        elements.urlInput.value = '';
        state.files = [];
        elements.fileInput.value = '';
        elements.pagesInput.value = '';
        elements.doubleSidedInput.checked = true;
        if (elements.textInput) {
            elements.textInput.value = '';
        }
        updateUI();
    }

    // Update download link for text files
    function updateDownloadLink(file) {
        clearDownloadLink();
        if (!elements.downloadFileBtn || !file) {
            return;
        }
        const url = URL.createObjectURL(file);
        currentDownloadUrl = url;
        elements.downloadFileBtn.href = url;
        elements.downloadFileBtn.download = file.name || 'text.txt';
    }

    // Clear download link and revoke URL
    function clearDownloadLink() {
        if (currentDownloadUrl) {
            URL.revokeObjectURL(currentDownloadUrl);
            currentDownloadUrl = null;
        }
        if (elements.downloadFileBtn) {
            elements.downloadFileBtn.removeAttribute('href');
            elements.downloadFileBtn.removeAttribute('download');
        }
    }

    // Trigger download manually when using button element
    function triggerDownload(e) {
        if (!elements.downloadFileBtn || !elements.downloadFileBtn.href) {
            e.preventDefault();
        }
        // Anchor handles download via href+download
    }

    // Upload files to server
    function uploadFiles() {
        if (state.isUploading || state.previewRequest || state.files.length === 0) {
            return;
        }

        const pages = elements.pagesInput.value.trim();
        if (pages && !/^[0-9,\-\s]+$/.test(pages)) {
            showToast('页码格式错误，请使用数字、逗号和连字符', 'error');
            elements.pagesInput.focus();
            return;
        }

        state.isUploading = true;
        updateUploadControls();

        // Disable buttons
        elements.clearBtn.disabled = true;
        elements.printBtnText.style.display = 'none';
        elements.printSpinner.style.display = 'inline-block';

        // Show progress bar
        elements.uploadProgress.classList.add('active');
        updateProgress(0, '准备上传...');

        // Create FormData
        const formData = new FormData();
        const copies = elements.copiesInput.value;
        const doubleSided = elements.doubleSidedInput.checked;

        // Add files to FormData
        const isText = state.selectedType === 'text';
        const files = isText && state.previewPdf ? [state.previewPdf] : state.files;
        files.forEach(file => {
            formData.append('file', file);
        });
        formData.append('copies', copies);
        if (pages) {
            formData.append('pages', pages);
        }
        formData.append('double_sided', doubleSided ? 'true' : 'false');
        if (isText && !state.previewPdf) {
            formData.append('markdown', elements.markdownInput.checked ? 'true' : 'false');
            formData.append('text_font_size', elements.textFontSizeInput.value);
        }

        // Upload using XMLHttpRequest for progress tracking
        const xhr = new XMLHttpRequest();

        xhr.upload.addEventListener('progress', (e) => {
            if (e.lengthComputable) {
                const percentComplete = Math.round((e.loaded / e.total) * 100);
                updateProgress(percentComplete, `上传中... ${percentComplete}%`);
            }
        });

        xhr.addEventListener('load', () => {
            if (xhr.status === 200) {
                try {
                    const response = JSON.parse(xhr.responseText);
                    handleUploadSuccess(response);
                } catch (e) {
                    handleUploadError('服务器响应格式错误');
                }
            } else {
                try {
                    const response = JSON.parse(xhr.responseText);
                    handleUploadError(response.message || '上传失败');
                } catch (e) {
                    handleUploadError(`上传失败 (HTTP ${xhr.status})`);
                }
            }
        });

        xhr.addEventListener('error', () => {
            handleUploadError('网络错误，请检查连接');
        });

        xhr.addEventListener('abort', () => {
            handleUploadError('上传已取消');
        });

        xhr.open('POST', '/api/upload');
        xhr.send(formData);
    }

    // Handle upload success
    function handleUploadSuccess(response) {
        state.isUploading = false;
        updateUploadControls();

        // Hide progress bar
        elements.uploadProgress.classList.remove('active');

        // Build success message
        let message = response.message || '文件已发送到打印机';

        if (response.details) {
            const details = [];
            if (response.details.total_images) {
                details.push(`图片数量: ${response.details.total_images}`);
            }
            if (response.details.original_format) {
                details.push(`原始格式: ${response.details.original_format.toUpperCase()}`);
            }
            if (response.details.total_pages) {
                details.push(`总页数: ${response.details.total_pages}`);
            }
            if (response.details.page_ranges) {
                details.push(`打印页码: ${response.details.page_ranges}`);
            }
            if (Object.prototype.hasOwnProperty.call(response.details, 'double_sided')) {
                details.push(`双面打印: ${response.details.double_sided ? '是' : '否'}`);
            }

            if (details.length > 0) {
                message += '<br><small>' + details.join(' | ') + '</small>';
            }
        }

        showToast(message, 'success', false);

        // Reset UI
        clearFiles();
        elements.copiesInput.value = 1;
        elements.pagesInput.value = '';
        elements.doubleSidedInput.checked = true;
        elements.printBtnText.style.display = 'inline';
        elements.printSpinner.style.display = 'none';
        elements.clearBtn.disabled = false;
    }

    // Handle upload error
    function handleUploadError(message) {
        state.isUploading = false;
        updateUploadControls();

        // Hide progress bar
        elements.uploadProgress.classList.remove('active');

        // Show error message
        showToast(message, 'error');

        // Re-enable buttons
        elements.clearBtn.disabled = false;
        elements.printBtnText.style.display = 'inline';
        elements.printSpinner.style.display = 'none';
    }

    function updateUploadControls() {
        for (const input of [
            elements.urlInput, elements.urlReaderMode, elements.urlIncludeImages,
            elements.textInput, elements.markdownInput, elements.textFontSizeInput
        ]) {
            input.disabled = state.isUploading;
        }
        updatePreviewControls();
    }

    // Update progress bar
    function updateProgress(percent, text) {
        elements.progressBar.style.width = percent + '%';
        elements.progressBar.textContent = text;
    }

    // Format file size
    function formatFileSize(bytes) {
        if (bytes === 0) return '0 Bytes';
        const k = 1024;
        const sizes = ['Bytes', 'KB', 'MB', 'GB'];
        const i = Math.floor(Math.log(bytes) / Math.log(k));
        return Math.round(bytes / Math.pow(k, i) * 100) / 100 + ' ' + sizes[i];
    }

    // Show toast notification
    function showToast(message, type = 'info', autoHide = true) {
        const config = {
            text: message,
            heading: type === 'success' ? '成功！' : type === 'error' ? '错误！' : type === 'warning' ? '警告！' : '提示',
            icon: type,
            showHideTransition: 'fade',
            allowToastClose: true,
            hideAfter: autoHide ? 5000 : false,
            stack: 5,
            position: 'top-center'
        };

        if (window.$ && $.toast) {
            $.toast(config);
        } else {
            alert(config.heading + '\n' + message);
        }
    }

    // Initialize on DOM ready
    if (document.readyState === 'loading') {
        document.addEventListener('DOMContentLoaded', init);
    } else {
        init();
    }

})();
