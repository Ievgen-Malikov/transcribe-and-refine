import { HISTORY_LIMIT, normalizeResult, getHistory, appendHistory, clearHistory as clearSavedHistory } from './history.mjs';
import { readUploadEvents } from './upload-stream.mjs';

const APP_CONFIG = window.APP_CONFIG || {};
const UI_LANGUAGE_STORAGE_KEY = 'uiLanguage';

const UI_LANGUAGES = {
    en: 'English', de: 'Deutsch', es: 'Español', fr: 'Français',
    ru: 'Русский', uk: 'Українська', zh: '中文',
};
const supportedUiLanguages = APP_CONFIG.supportedUiLanguages || Object.keys(UI_LANGUAGES);
const defaultUiLanguage = supportedUiLanguages.includes(APP_CONFIG.defaultUiLanguage)
    ? APP_CONFIG.defaultUiLanguage : 'en';

const ENGINE_META = {
    vosk: {
        titleKey: 'engines.vosk.title',
        descriptionKey: 'engines.vosk.description',
    },
    whisper: {
        titleKey: 'engines.whisper.title',
        descriptionKey: 'engines.whisper.description',
    },
};

const uploadArea = document.getElementById('uploadArea');
const fileInput = document.getElementById('fileInput');
const fileList = document.getElementById('fileList');
const uploadBtn = document.getElementById('uploadBtn');
const clearHistoryBtn = document.getElementById('clearHistoryBtn');
const uiLanguageMenu = document.getElementById('uiLanguageMenu');
const uiLanguageMenuToggle = document.getElementById('uiLanguageMenuToggle');
const uiLanguageMenuCurrent = document.getElementById('uiLanguageMenuCurrent');
const uiLanguageMenuDropdown = document.getElementById('uiLanguageMenuDropdown');
const historyEmpty = document.getElementById('historyEmpty');
const uploadFeedback = document.getElementById('uploadFeedback');
const progress = document.getElementById('progress');
const results = document.getElementById('results');
const progressText = document.getElementById('progressText');
const progressDetails = document.getElementById('progressDetails');
const resultsSection = document.getElementById('resultsSection');
const uploadLimitBadge = document.getElementById('uploadLimitBadge');
const uploadHintText = document.getElementById('uploadHintText');
const engineOptions = document.getElementById('engineOptions');
const audioLanguageOptions = document.getElementById('audioLanguageOptions');
const healthBadge = document.getElementById('healthBadge');
const healthSummary = document.getElementById('healthSummary');
const localProcessingStatus = document.getElementById('localProcessingStatus');
const cloudRefinerStatus = document.getElementById('cloudRefinerStatus');
const whisperStatus = document.getElementById('whisperStatus');

let translations = {};
let selectedFiles = [];
let selectedEngine = APP_CONFIG.defaultEngine || 'vosk';
let selectedAudioLanguage = APP_CONFIG.defaultAudioLanguage || 'en';
let currentUiLanguage = 'en';
let latestHealthState = null;
let currentResultsView = [];
let isUiLanguageMenuOpen = false;
let activeUpload = null;
let notice = null;
let languageRequest = 0;
let languageLoadFailed = false;

function hasUiLanguageMenu() {
    return Boolean(uiLanguageMenu && uiLanguageMenuToggle && uiLanguageMenuCurrent && uiLanguageMenuDropdown);
}

function getNestedValue(target, path) {
    return path.split('.').reduce((value, segment) => value?.[segment], target);
}

function interpolate(template, variables = {}) {
    return Object.entries(variables).reduce((output, [key, value]) => {
        return output.replaceAll(`{${key}}`, String(value));
    }, template);
}

function t(key, variables = {}) {
    const rawValue = getNestedValue(translations, key);
    if (typeof rawValue !== 'string') {
        return key;
    }
    return interpolate(rawValue, variables);
}

function normalizeLanguageCode(code) {
    return supportedUiLanguages.includes(code) ? code : defaultUiLanguage;
}

function detectInitialUiLanguage() {
    try {
        return normalizeLanguageCode(localStorage.getItem(UI_LANGUAGE_STORAGE_KEY));
    } catch {
        return defaultUiLanguage;
    }
}

function getAllowedExtensionsLabel() {
    return (APP_CONFIG.allowedExtensions || [])
        .map((extension) => extension.toUpperCase())
        .join(' · ');
}

function getLanguageLabel(languageCode) {
    return t(`languages.${languageCode}`);
}

function getEngineLabel(engineCode) {
    return t(ENGINE_META[engineCode]?.titleKey || engineCode);
}

function formatFileSize(bytes) {
    const units = ['byte', 'kilobyte', 'megabyte', 'gigabyte'];
    const index = bytes > 0 ? Math.min(Math.floor(Math.log2(bytes) / 10), units.length - 1) : 0;
    return new Intl.NumberFormat(currentUiLanguage, {
        style: 'unit', unit: units[index], unitDisplay: 'short', maximumFractionDigits: 1,
    }).format(bytes / 1024 ** index);
}

function formatTimestamp(result) {
    const timestampIso = result.timestampIso || result.timestamp_iso;
    if (timestampIso && Number.isFinite(Date.parse(timestampIso))) {
        return new Intl.DateTimeFormat(currentUiLanguage, {
            dateStyle: 'medium',
            timeStyle: 'short',
        }).format(new Date(timestampIso));
    }

    if (result.timestamp) {
        return result.timestamp;
    }

    return t('history.justNow');
}

function getWhisperAvailability() {
    if (!latestHealthState || latestHealthState.status === 'error') return null;
    return latestHealthState.whisper_available;
}

function isOpenAiConfigured() {
    return Boolean(latestHealthState?.openai_configured);
}

function isProcessingAllowed() {
    return isOpenAiConfigured() && (selectedEngine !== 'whisper' || getWhisperAvailability() === true);
}

function selectionExceedsLimit() {
    return selectedFiles.reduce((total, file) => total + file.size, 0) > APP_CONFIG.maxContentLengthBytes;
}

function canSubmitSelection() {
    return !activeUpload && selectedFiles.length > 0 && isProcessingAllowed() && !selectionExceedsLimit();
}

function updateUploadButtonState() {
    uploadBtn.disabled = !canSubmitSelection();
    const buttonLabel = uploadBtn.querySelector('[data-i18n]') || uploadBtn;
    buttonLabel.textContent = t(activeUpload ? 'progress.working' : 'actions.process');
}

function getUploadFeedbackMessage() {
    if (selectionExceedsLimit()) {
        return t('errors.file_too_large', { max_size_mb: APP_CONFIG.maxContentLengthMb });
    }
    if (notice) {
        return notice.messageKey
            ? t(notice.messageKey, notice)
            : localizeError(notice);
    }
    if (latestHealthState?.status === 'error') return t('health.summary.degraded');
    if (latestHealthState && !isOpenAiConfigured()) return t('health.summary.openaiMissing');
    return '';
}

function renderFeedback() {
    const languageError = languageLoadFailed ? t('errors.language_load_failed') : '';
    uploadFeedback.textContent = [getUploadFeedbackMessage(), languageError].filter(Boolean).join(' ');
}

function setUploadingState(context) {
    activeUpload = context;
    const busy = Boolean(context);
    progress.classList.toggle('active', busy);
    fileInput.disabled = busy;
    uploadArea.disabled = busy;
    clearHistoryBtn.disabled = busy;
    document.querySelectorAll('#fileList button, #audioLanguageOptions select').forEach((el) => {
        el.disabled = busy;
    });
    renderEngineOptions();
    updateUploadButtonState();
}

function updateHistoryState() {
    resultsSection.hidden = false;
    const empty = currentResultsView.length === 0;
    historyEmpty.hidden = !empty;
    clearHistoryBtn.hidden = empty;
}

function localizeError(payload) {
    const errorCode = payload?.error_code;
    const details = { ...(payload?.error_details || {}) };

    if (errorCode === 'model_missing' && APP_CONFIG.supportedAudioLanguages.includes(details.language)) {
        details.language = getLanguageLabel(details.language);
    }
    if (Array.isArray(details.allowed_extensions)) {
        details.allowed_extensions = details.allowed_extensions
            .map((extension) => (extension.startsWith('.') ? extension : `.${extension}`))
            .join(', ');
    }

    if (errorCode) {
        const translated = t(`errors.${errorCode}`, details);
        if (translated !== `errors.${errorCode}`) {
            return translated;
        }
    }

    return payload?.error || t('errors.generic');
}

function renderStaticTranslations() {
    document.title = t('meta.title');
    document.documentElement.lang = currentUiLanguage;

    document.querySelectorAll('[data-i18n]').forEach((element) => {
        element.textContent = t(element.dataset.i18n);
    });

    if (uploadLimitBadge) {
        uploadLimitBadge.textContent = t('upload.limitBadge', { maxSizeMb: APP_CONFIG.maxContentLengthMb });
    }
    uploadHintText.textContent = t('upload.hint', {
        extensions: getAllowedExtensionsLabel(),
    });

    if (activeUpload) {
        renderProgress(activeUpload);
    } else {
        progressText.textContent = t('progress.idleTitle');
        progressDetails.textContent = t('progress.idleDescription');
    }
}

function setUiLanguageMenuOpen(isOpen) {
    if (!hasUiLanguageMenu()) {
        return;
    }

    isUiLanguageMenuOpen = isOpen;
    uiLanguageMenuDropdown.hidden = !isOpen;
    uiLanguageMenuToggle.setAttribute('aria-expanded', String(isOpen));
}

function renderUiLanguageMenu() {
    if (!hasUiLanguageMenu()) return;
    uiLanguageMenuCurrent.textContent = UI_LANGUAGES[currentUiLanguage];
    uiLanguageMenuToggle.setAttribute('aria-label', t('settings.uiLanguage') + ' · ' + UI_LANGUAGES[currentUiLanguage]);
    uiLanguageMenuDropdown.replaceChildren();
    for (const code of supportedUiLanguages) {
        const option = document.createElement('button');
        option.type = 'button';
        option.className = 'language-menu-option';
        option.dataset.languageCode = code;
        option.lang = code;
        option.textContent = UI_LANGUAGES[code];
        if (code === currentUiLanguage) {
            option.classList.add('is-active');
            option.setAttribute('aria-current', 'true');
        }
        uiLanguageMenuDropdown.appendChild(option);
    }
}

function createChoiceCard({ value, checked, title, description, disabled, onChange }) {
    const label = document.createElement('label');
    label.className = `choice-card${checked ? ' is-selected' : ''}${disabled ? ' is-disabled' : ''}`;

    const input = document.createElement('input');
    input.type = 'radio';
    input.name = 'engine';
    input.value = value;
    input.checked = checked;
    input.disabled = disabled;
    input.addEventListener('change', () => onChange(value));

    const content = document.createElement('div');
    content.className = 'choice-content';

    const titleElement = document.createElement('div');
    titleElement.className = 'choice-title';
    titleElement.textContent = title;

    content.appendChild(titleElement);

    if (description) {
        const descriptionElement = document.createElement('div');
        descriptionElement.className = 'choice-description';
        descriptionElement.textContent = description;
        content.appendChild(descriptionElement);
    }

    label.appendChild(input);
    label.appendChild(content);
    return label;
}

function renderEngineOptions() {
    engineOptions.replaceChildren();

    const whisperAvailable = getWhisperAvailability();
    if (selectedEngine === 'whisper' && whisperAvailable === false) {
        selectedEngine = 'vosk';
    }

    (APP_CONFIG.supportedEngines || ['vosk', 'whisper']).forEach((engineCode) => {
        const isDisabled = engineCode === 'whisper' && whisperAvailable !== true;
        let descriptionKey = ENGINE_META[engineCode].descriptionKey;
        if (isDisabled) {
            descriptionKey = latestHealthState ? 'health.unknown' : 'health.loading';
            if (whisperAvailable === false) descriptionKey = 'health.whisperUnavailable';
        }

        engineOptions.appendChild(createChoiceCard({
            value: engineCode,
            checked: engineCode === selectedEngine,
            title: getEngineLabel(engineCode),
            description: t(descriptionKey),
            disabled: isDisabled || Boolean(activeUpload),
            onChange: (value) => {
                selectedEngine = value;
                engineOptions.querySelectorAll('.choice-card').forEach((card) => {
                    card.classList.toggle('is-selected', card.querySelector('input').checked);
                });
                updateUploadButtonState();
            },
        }));
    });
}

function renderAudioLanguageOptions() {
    const select = document.createElement('select');
    select.id = 'audioLanguageSelect';
    select.name = 'audio-language';
    select.setAttribute('aria-label', t('settings.audioLanguage'));
    const codes = APP_CONFIG.supportedAudioLanguages || [];
    const collator = new Intl.Collator(currentUiLanguage);
    const orderedCodes = codes.filter(code => code !== 'en')
        .sort((left, right) => collator.compare(getLanguageLabel(left), getLanguageLabel(right)));
    if (codes.includes('en')) orderedCodes.unshift('en');
    for (const languageCode of orderedCodes) {
        select.add(new Option(getLanguageLabel(languageCode), languageCode));
    }
    select.value = selectedAudioLanguage;
    select.disabled = Boolean(activeUpload);
    select.addEventListener('change', () => { selectedAudioLanguage = select.value; });
    audioLanguageOptions.replaceChildren(select);
}

function textElement(tag, className, text) {
    const element = document.createElement(tag);
    element.className = className;
    element.textContent = text;
    return element;
}

function renderFileList() {
    document.getElementById('queue').hidden = selectedFiles.length === 0;
    document.getElementById('queueHeading').textContent = t('upload.queued', { count: selectedFiles.length });
    fileList.replaceChildren();
    selectedFiles.forEach((file, index) => {
        const row = document.createElement('li');
        row.className = 'file-item';
        const format = textElement('span', 'file-format', file.name.split('.').pop().toUpperCase());
        format.setAttribute('aria-hidden', 'true');
        const details = document.createElement('div');
        details.className = 'file-detail';
        details.append(textElement('span', 'file-name', file.name),
            textElement('span', 'file-size', formatFileSize(file.size)));
        const remove = textElement('button', 'file-remove', '×');
        remove.type = 'button';
        remove.dataset.removeIndex = index;
        remove.disabled = Boolean(activeUpload);
        remove.setAttribute('aria-label', t('actions.removeFile') + ' · ' + file.name);
        remove.title = remove.getAttribute('aria-label');
        row.append(format, details, remove);
        fileList.appendChild(row);
    });
}

function handleFiles(files) {
    if (activeUpload) return;
    notice = null;
    for (const file of files) {
        const extension = file.name.includes('.') ? file.name.split('.').pop().toLowerCase() : '';
        if (!APP_CONFIG.allowedExtensions.includes(extension)) {
            notice = { error_code: 'unsupported_format', error_details: {
                extension: file.name, allowed_extensions: APP_CONFIG.allowedExtensions,
            } };
            continue;
        }
        const alreadyQueued = selectedFiles.some((item) =>
            item.name === file.name && item.size === file.size && item.lastModified === file.lastModified
        );
        if (!alreadyQueued) {
            selectedFiles.push(file);
        }
    }
    fileInput.value = '';
    renderFileList();
    renderFeedback();
    updateUploadButtonState();
}

function removeFile(index) {
    if (activeUpload) return;
    selectedFiles.splice(index, 1);
    renderFileList();
    renderFeedback();
    updateUploadButtonState();
    (fileList.querySelectorAll('button')[Math.min(index, selectedFiles.length - 1)] || uploadArea).focus();
}

function createResultOutput(file, version, recordingName) {
    const group = document.getElementById('resultOutput').content.firstElementChild.cloneNode(true);
    group.setAttribute('aria-label', version);
    group.querySelector('.output-title').textContent = version;
    const baseUrl = '/download/' + encodeURIComponent(file);
    const preview = group.querySelector('.preview-link');
    preview.href = baseUrl + '?mode=preview';
    preview.querySelector('span').textContent = t('actions.open');
    const context = { version: `${version} · ${recordingName}` };
    preview.setAttribute('aria-label', t('actions.openInTab', context));
    const txt = group.querySelector('.txt-link');
    txt.href = baseUrl;
    const md = group.querySelector('.md-link');
    md.href = baseUrl + '?mode=markdown';
    txt.setAttribute('aria-label', t('actions.downloadFormat', { ...context, format: 'TXT' }));
    md.setAttribute('aria-label', t('actions.downloadFormat', { ...context, format: 'Markdown (MD)' }));
    return group;
}

function createResultElement(result) {
    const item = document.createElement('article');
    const hasTranscript = result.status === 'success' || result.status === 'partial';
    item.className = 'result-item ' + (hasTranscript ? result.status : 'error');
    const name = textElement('h3', 'result-filename', result.filename);
    const meta = document.createElement('div');
    meta.className = 'result-meta';
    const time = textElement('time', 'meta-chip', formatTimestamp(result));
    if (result.timestampIso) time.dateTime = result.timestampIso;
    meta.appendChild(time);
    if (result.engine) meta.appendChild(textElement('span', 'meta-chip', getEngineLabel(result.engine)));
    if (result.language) meta.appendChild(textElement('span', 'meta-chip', getLanguageLabel(result.language)));
    item.append(name, meta);
    if (hasTranscript) {
        if (result.status === 'partial') {
            const message = result.error_code ? localizeError(result) : t('errors.refinement_failed');
            item.appendChild(textElement('p', 'result-status partial', message));
        }
        for (const [file, label] of [
            [result.transcript_file, 'history.downloadTranscript'],
            [result.refined_file, 'history.downloadRefined'],
        ]) {
            if (typeof file !== 'string' || !file || !file.isWellFormed()) continue;
            item.appendChild(createResultOutput(file, t(label), result.filename));
        }
    } else {
        item.append(textElement('div', 'result-status error', t('history.errorLabel')),
            textElement('p', 'panel-description', localizeError(result)));
    }
    return item;
}

function displayResults(resultsData) {
    currentResultsView = resultsData.map(normalizeResult);
    results.replaceChildren(...currentResultsView.map(createResultElement));
    updateHistoryState();
}

function addSingleResult(result) {
    const normalized = normalizeResult(result);
    currentResultsView.unshift(normalized);
    results.prepend(createResultElement(normalized));
    if (currentResultsView.length > HISTORY_LIMIT) {
        currentResultsView.pop();
        results.lastElementChild.remove();
    }
    appendHistory(normalized);
    updateHistoryState();
}

function showGeneralError(payload) {
    notice = typeof payload === 'string' ? { error: payload } : payload;
    renderFeedback();
}

function clearHistory() {
    if (!activeUpload && confirm(t('actions.confirmClearHistory'))) {
        clearSavedHistory();
        displayResults([]);
        uploadArea.focus();
    }
}

function renderProgress({ processedCount, totalFiles, engine, language }) {
    progressText.textContent = t(totalFiles === 1 ? 'progress.processingSingle' : 'progress.processingMultiple', { count: totalFiles });
    progressDetails.textContent = t('progress.details', {
        processedCount,
        totalFiles,
        engine: getEngineLabel(engine),
        language: getLanguageLabel(language),
    });
}

function acceptFileResult(result, context) {
    const file = selectedFiles[0];
    // Multipart parsers may change a filename. Only older servers require a name match.
    const matches = result.file_index === undefined
        ? result.filename === file?.name
        : result.file_index === context.processedCount;
    if (!file || !matches) throw new Error('Unexpected file in upload response.');
    context.processedCount++;
    if (result.status === 'success') context.succeeded++;
    if (result.status === 'partial') context.partial++;
    addSingleResult({ ...result, filename: file.name });
    selectedFiles.shift();
    renderFileList();
    renderProgress(context);
}

function renderHealthPanel() {
    const health = latestHealthState;
    const healthStatus = health?.status || 'loading';
    healthBadge.className = `status-chip ${healthStatus}`;
    healthBadge.textContent = health ? t(`health.badges.${healthStatus}`) : t('health.loading');

    if (!health || health.status === 'error') {
        healthSummary.textContent = t(health ? 'health.summary.degraded' : 'status.loading');
        const state = t(health ? 'health.unknown' : 'health.loading');
        localProcessingStatus.textContent = state;
        cloudRefinerStatus.textContent = state;
        whisperStatus.textContent = state;
        return;
    }

    if (health.status === 'ok' && health.openai_configured) {
        healthSummary.textContent = t('health.summary.ready');
    } else if (health.status === 'warning' && !health.openai_configured) {
        healthSummary.textContent = t('health.summary.openaiMissing');
    } else {
        healthSummary.textContent = t('health.summary.degraded');
    }

    localProcessingStatus.textContent = t('health.localReady');
    cloudRefinerStatus.textContent = health.openai_configured
        ? t('health.openaiConfigured')
        : t('health.openaiMissing');
    whisperStatus.textContent = health.whisper_available
        ? t('health.whisperAvailable')
        : t('health.whisperUnavailable');
}

async function loadHealth() {
    try {
        const response = await fetch('/health', { cache: 'no-store' });
        if (!response.ok) throw new Error('Health check failed');
        latestHealthState = await response.json();
    } catch (error) {
        latestHealthState = {
            status: 'error',
            openai_configured: false,
            whisper_available: false,
        };
    }

    renderEngineOptions();
    renderHealthPanel();
    renderFeedback();
    updateUploadButtonState();
}

async function loadTranslations(languageCode) {
    const response = await fetch(`/static/i18n/${languageCode}.json`, { cache: 'no-store' });
    if (!response.ok) {
        throw new Error(`Failed to load translations for ${languageCode}`);
    }
    return response.json();
}

async function setUiLanguage(languageCode, { remember = false } = {}) {
    const normalizedLanguage = normalizeLanguageCode(languageCode);
    const request = ++languageRequest;
    let nextTranslations;
    try {
        nextTranslations = await loadTranslations(normalizedLanguage);
    } catch (error) {
        if (request !== languageRequest) return;
        throw error;
    }
    if (request !== languageRequest) return;
    languageLoadFailed = false;
    translations = nextTranslations;
    currentUiLanguage = normalizedLanguage;
    if (remember) {
        try {
            localStorage.setItem(UI_LANGUAGE_STORAGE_KEY, normalizedLanguage);
        } catch {
            // The selection still applies for this page.
        }
    }

    renderStaticTranslations();
    renderUiLanguageMenu();
    setUiLanguageMenuOpen(false);
    renderEngineOptions();
    renderAudioLanguageOptions();
    renderFileList();
    displayResults(currentResultsView.length > 0 ? currentResultsView : getHistory());
    renderHealthPanel();
    renderFeedback();
    updateUploadButtonState();
}

async function uploadSelectedFiles() {
    if (!canSubmitSelection()) {
        return;
    }

    const totalFiles = selectedFiles.length;
    const context = {
        succeeded: 0,
        partial: 0,
        totalFiles,
        engine: selectedEngine,
        language: selectedAudioLanguage,
        processedCount: 0,
    };

    renderProgress(context);
    notice = null;
    renderFeedback();
    setUploadingState(context);

    const formData = new FormData();
    selectedFiles.forEach((file) => {
        formData.append('files[]', file);
    });
    formData.append('engine', selectedEngine);
    formData.append('language', selectedAudioLanguage);

    try {
        const response = await fetch('/upload', { method: 'POST', body: formData });
        if (!response.ok) {
            const problem = await response.json().catch(() => ({ error_code: 'generic' }));
            showGeneralError(problem);
            return;
        }
        for await (const event of readUploadEvents(response.body)) {
            if (!event.status) {
                showGeneralError(event);
                return;
            }
            acceptFileResult(event, context);
        }
        if (context.processedCount !== totalFiles) throw new Error('Missing file results.');
        notice = {
            messageKey: context.succeeded === totalFiles ? 'progress.complete' : 'progress.partial',
            total: totalFiles, succeeded: context.succeeded + context.partial,
        };
        renderFeedback();
    } catch {
        showGeneralError({ error_code: 'interrupted' });
    } finally {
        setUploadingState(null);
    }
}

function attachEventListeners() {
    uploadArea.addEventListener('click', () => {
        fileInput.click();
    });

    if (hasUiLanguageMenu()) {
        uiLanguageMenuToggle.addEventListener('click', () => {
            setUiLanguageMenuOpen(!isUiLanguageMenuOpen);
        });

        uiLanguageMenuDropdown.addEventListener('click', (event) => {
            const option = event.target.closest('[data-language-code]');
            if (!option) {
                return;
            }

            setUiLanguageMenuOpen(false);
            uiLanguageMenuToggle.focus();
            void setUiLanguage(option.dataset.languageCode, { remember: true }).catch(() => {
                languageLoadFailed = true;
                renderFeedback();
            });
        });
    }

    fileInput.addEventListener('change', (event) => {
        handleFiles(event.target.files);
    });

    uploadArea.addEventListener('dragover', (event) => {
        event.preventDefault();
        uploadArea.classList.add('drag-over');
    });

    uploadArea.addEventListener('dragleave', () => {
        uploadArea.classList.remove('drag-over');
    });

    uploadArea.addEventListener('drop', (event) => {
        event.preventDefault();
        uploadArea.classList.remove('drag-over');
        handleFiles(event.dataTransfer.files);
    });

    fileList.addEventListener('click', (event) => {
        const button = event.target.closest('[data-remove-index]');
        if (!button) {
            return;
        }

        removeFile(Number(button.dataset.removeIndex));
    });

    uploadBtn.addEventListener('click', uploadSelectedFiles);
    clearHistoryBtn.addEventListener('click', clearHistory);

    if (hasUiLanguageMenu()) {
        uiLanguageMenu.addEventListener('keydown', (event) => {
            if (event.key === 'Escape' && isUiLanguageMenuOpen) {
                setUiLanguageMenuOpen(false);
                uiLanguageMenuToggle.focus();
            }
        });
        document.addEventListener('click', (event) => {
            if (!uiLanguageMenu.contains(event.target)) {
                setUiLanguageMenuOpen(false);
            }
        });
    }
}

async function initializeApp() {
    try {
        await setUiLanguage(detectInitialUiLanguage());
        updateUploadButtonState();
        attachEventListeners();
        await loadHealth();
    } catch (error) {
        console.error('Initialization error:', error);
        showGeneralError('Failed to initialize the interface.');
    }
}

void initializeApp();
