const STORAGE_KEY = 'transcriptionHistory';
export const HISTORY_LIMIT = 50;

export function normalizeResult(result) {
    return {
        ...result,
        timestampIso: result.timestampIso || result.timestamp_iso || (result.timestamp ? null : new Date().toISOString()),
        transcript_file: result.transcript_file || result.transcribed_file,
        transcript_display: result.transcript_display || result.transcribed_display,
    };
}

function readStoredResult(record) {
    // Keep usable filenames and links when unrelated metadata in browser storage is damaged.
    const { error_details: details, ...metadata } = record;
    const result = Object.fromEntries(Object.entries(metadata).filter(([, value]) => typeof value === 'string'));
    if (details && typeof details === 'object' && !Array.isArray(details)) {
        result.error_details = Object.fromEntries(Object.entries(details).filter(([, value]) =>
            typeof value === 'string' || typeof value === 'number'
        ));
        if (Array.isArray(details.allowed_extensions)) {
            result.error_details.allowed_extensions = details.allowed_extensions.filter(value => typeof value === 'string');
        }
    }
    return normalizeResult(result);
}

export function getHistory(storage) {
    try {
        const saved = (storage ?? window.localStorage).getItem(STORAGE_KEY);
        const records = JSON.parse(saved || '[]');
        if (!Array.isArray(records)) return [];
        return records.filter((item) => typeof item?.filename === 'string').slice(0, HISTORY_LIMIT).map(readStoredResult);
    } catch {
        return [];
    }
}

export function appendHistory(result, storage) {
    try {
        const records = [normalizeResult(result), ...getHistory(storage)].slice(0, HISTORY_LIMIT);
        (storage ?? window.localStorage).setItem(STORAGE_KEY, JSON.stringify(records));
    } catch {
        // Browser storage may be full or disabled; the page still shows the result.
    }
}

export function clearHistory(storage) {
    try {
        (storage ?? window.localStorage).removeItem(STORAGE_KEY);
    } catch {
        // Session results can still be cleared when browser storage is disabled.
    }
}
