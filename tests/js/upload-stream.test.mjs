import assert from 'node:assert/strict';
import { test } from 'node:test';
import { readUploadEvents } from '../../static/js/upload-stream.mjs';

function stream(text, bytesPerChunk = 1024) {
    const bytes = new TextEncoder().encode(text);
    return new ReadableStream({
        start(controller) {
            for (let offset = 0; offset < bytes.length; offset += bytesPerChunk) {
                controller.enqueue(bytes.slice(offset, offset + bytesPerChunk));
            }
            controller.close();
        },
    });
}

const completedFile = { status: 'success', filename: 'Запись 🎶.mp4', transcript_file: 'out.txt', refined_file: 'edit.txt' };
const event = (data) => 'data: ' + JSON.stringify(data) + '\n\n';

test('decodes UTF-8 and CRLF split across one-byte chunks, ignoring SSE comments', async () => {
    const input = (': heartbeat\n\n' + event(completedFile) + event({ done: true })).replaceAll('\n', '\r\n');
    const received = [];
    for await (const result of readUploadEvents(stream(input, 1))) received.push(result);
    assert.deepEqual(received, [completedFile]);
});

test('keeps confirmed results when a later event or terminal marker is missing or invalid', async () => {
    for (const suffix of ['', 'data: {"status"', 'data: []\n\n', 'data: {broken}\n\n',
        event({ status: 'success' }), event({ done: 'yes' }),
        event({ status: 'partial', filename: 'bad.wav', transcript_file: 7 })]) {
        const received = [];
        await assert.rejects(async () => {
            for await (const result of readUploadEvents(stream(event(completedFile) + suffix))) received.push(result);
        });
        assert.deepEqual(received, [completedFile]);
    }
});

test('decodes partial and per-file errors without stopping the rest of the batch', async () => {
    const partial = { status: 'partial', filename: 'first.wav', transcript_file: 'first.txt', error_code: 'refinement_failed' };
    const failed = { status: 'error', filename: 'second.mp4', error_code: 'no_audio_stream' };
    const received = [];
    for await (const item of readUploadEvents(stream([partial, failed, {done: true}].map(event).join('')))) {
        received.push(item);
    }
    assert.deepEqual(received, [partial, failed]);
});

test('reports server errors and rejects a result sent after the end marker', async () => {
    const received = [];
    const serverError = { error: 'Service unavailable', error_code: 'audio_processing_failed' };
    await assert.rejects(async () => {
        const chunks = stream([serverError, { done: true }, completedFile].map(event).join(''));
        for await (const result of readUploadEvents(chunks)) received.push(result);
    });
    assert.deepEqual(received, [serverError]);
});
