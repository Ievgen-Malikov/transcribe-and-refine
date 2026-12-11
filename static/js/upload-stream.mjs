// The upload endpoint emits one JSON result per recording followed by { done: true }.
function isResult(event) {
    if (typeof event?.filename !== 'string') return false;
    if (event.status === 'error') return typeof event.error === 'string' || typeof event.error_code === 'string';
    const transcriptFile = event.transcript_file || event.transcribed_file;
    if (typeof transcriptFile !== 'string' || !transcriptFile) return false;
    return event.status === 'partial' || (event.status === 'success' && typeof event.refined_file === 'string');
}

export async function* readUploadEvents(body) {
    const text = body.pipeThrough(new TextDecoderStream('utf-8', { fatal: true }));
    let pending = '';
    let done = false;
    for await (const chunk of text) {
        const blocks = (pending + chunk).split(/\r?\n\r?\n/);
        pending = blocks.pop();
        for (const block of blocks) {
            const data = block.split(/\r?\n/).filter((line) => line.startsWith('data:'))
                .map((line) => line.slice(5).trimStart()).join('\n');
            if (!data) continue; // A heartbeat or a comment.
            const event = JSON.parse(data);
            if (done) throw new Error('Unexpected event after upload completion.');
            if (event?.done === true) {
                done = true;
            } else if (isResult(event) || (typeof event?.error === 'string' && !event.status)) {
                yield event;
            } else {
                throw new Error('Invalid upload result.');
            }
        }
    }
    if (!done || pending.trim()) throw new Error('Incomplete upload stream.');
}
