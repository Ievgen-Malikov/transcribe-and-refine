import assert from 'node:assert/strict';
import { test } from 'node:test';
import { getHistory, appendHistory, clearHistory, HISTORY_LIMIT } from '../../static/js/history.mjs';

function memoryStorage(data) {
    const entries = new Map([['transcriptionHistory', data]]);
    return {
        getItem: (key) => entries.get(key),
        setItem: (key, value) => entries.set(key, value),
        removeItem: (key) => entries.delete(key),
    };
}

test('preserves old download fields and localized timestamps alongside new partial results', () => {
    const legacy = { status: 'success', filename: 'old.wav', timestamp: '11.12.2020', transcribed_file: 'saved.txt' };
    const storage = memoryStorage(JSON.stringify([null, legacy]));
    appendHistory({ status: 'partial', filename: 'new.mp4', timestamp_iso: '2026-12-01T12:00:00Z', transcript_file: 'new.txt' }, storage);
    const [recent, old] = getHistory(storage);
    assert.equal(recent.timestampIso, '2026-12-01T12:00:00Z');
    assert.equal(recent.transcript_file, 'new.txt');
    assert.equal(old.transcript_file, 'saved.txt');
    assert.equal(old.timestampIso, null);
    assert.equal(old.timestamp, legacy.timestamp);
    clearHistory(storage);
    assert.deepEqual(getHistory(storage), []);
});

test('recovers from invalid stored records and limits newest-first history', () => {
    const storage = memoryStorage('{invalid');
    assert.deepEqual(getHistory(storage), []);
    for (let i = 0; i <= HISTORY_LIMIT; i++) {
        appendHistory({ status: 'error', filename: i + '.wav' }, storage);
    }
    const history = getHistory(storage);
    assert.equal(history.length, HISTORY_LIMIT);
    assert.equal(history[0].filename, HISTORY_LIMIT + '.wav');
    assert.equal(history.at(-1).filename, '1.wav');
});

test('history blocked by browser permissions does not interrupt the current upload', () => {
    const denied = () => { throw new Error('Storage unavailable'); };
    const storage = { getItem: denied, setItem: denied, removeItem: denied };
    assert.deepEqual(getHistory(storage), []);
    assert.doesNotThrow(() => appendHistory({ status: 'error', filename: 'first.wav' }, storage));
    assert.doesNotThrow(() => clearHistory(storage));
});

test('a valid but non-list storage value starts a fresh history', () => {
    assert.deepEqual(getHistory(memoryStorage('{"old":true}')), []);
});
