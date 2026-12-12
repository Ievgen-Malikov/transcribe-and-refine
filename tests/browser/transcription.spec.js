const { test, expect, recording, openWorkspace, assertAccessible } = require('./fixtures');

test('keyboard file selection, busy state, real text downloads and persistent history', async ({ page, reload }) => {
    await openWorkspace(page);
    const submit = page.locator('#uploadBtn');
    await expect(submit).toBeDisabled();
    const picker = page.waitForEvent('filechooser');
    await page.locator('#uploadArea').focus();
    await page.keyboard.press('Enter');
    await (await picker).setFiles(recording('Interview.wav', 'hello world'));
    await expect(submit).toBeEnabled();
    const requests = [];
    let resume;
    const pending = new Promise(resolve => { resume = resolve; });
    await page.route('**/upload', route => {
        requests.push(route.request());
        resume(route);
    });
    await submit.click();
    const upload = await pending;
    await expect(page.locator('#progress')).toBeVisible();
    await expect(submit).toBeDisabled();
    await expect(page.locator('#fileList button')).toBeDisabled();
    await expect(page.locator('#audioLanguageSelect')).toBeDisabled();
    await submit.evaluate(button => button.click());
    await upload.continue();
    const result = page.locator('#results article');
    await expect(result).toContainText('Interview.wav');
    await expect(page.locator('#progress')).toBeHidden();
    await expect(page.locator('#fileList .file-item')).toHaveCount(0);
    expect(requests).toHaveLength(1);

    for (const [label, stem, text] of [
        ['Original transcript', 'Interview_transcript', 'hello world'],
        ['Edited text', 'Interview_refined', 'Hello world.'],
    ]) {
        const output = result.getByRole('group', { name: label, exact: true });
        const popup = page.waitForEvent('popup');
        await output.getByRole('link', { name: /Open in a new tab/ }).click();
        const preview = await popup;
        await expect(preview.locator('body')).toHaveText(text);
        expect(await preview.evaluate(() => document.contentType)).toBe('text/plain');
        await preview.close();
        for (const [format, extension, contents] of [
            ['TXT', 'txt', text], ['Markdown', 'md', '# Interview\n\n' + text + '\n'],
        ]) {
            const download = page.waitForEvent('download');
            await output.getByRole('link', { name: new RegExp('Download ' + format) }).click();
            const file = await download;
            expect(file.suggestedFilename()).toBe(stem + '.' + extension);
            const chunks = [];
            for await (const chunk of await file.createReadStream()) chunks.push(chunk);
            expect(Buffer.concat(chunks).toString()).toBe(contents);
        }
    }
    await reload();
    await expect(result).toContainText('Interview.wav');
    page.once('dialog', dialog => dialog.accept());
    await page.locator('#clearHistoryBtn').click();
    await expect(page.locator('#historyEmpty')).toBeVisible();
    await reload();
    await expect(result).toHaveCount(0);
});

test('multipart names with the same decoded spelling keep their original names and transcripts', async ({ page, reload }) => {
    await openWorkspace(page);
    const recordings = [['Q%22A.wav', 'first voice'], ['Q"A.wav', 'second voice']];
    await page.locator('#fileInput').setInputFiles(recordings.map(([name, text]) => recording(name, text)));
    await page.locator('#uploadBtn').click();
    await expect(page.locator('#fileList .file-item')).toHaveCount(0);
    await reload();
    for (const [name, text] of recordings) {
        const result = page.locator('#results article').filter({ has: page.getByRole('heading', { name, exact: true }) });
        const original = result.getByRole('group', { name: 'Original transcript' });
        const url = await original.getByRole('link', { name: /Download TXT/ }).getAttribute('href');
        const response = await page.request.get(url);
        expect(response.ok()).toBe(true);
        expect(await response.text()).toBe(text);
    }
});

test('legacy events without an index still work and a repeated index cannot consume the next file', async ({ page }) => {
    await openWorkspace(page);
    const events = [
        { filename: 'first.wav', status: 'partial', transcript_file: 'first.txt', error_code: 'refined_storage_failed' },
        { file_index: 0, filename: 'next.wav', status: 'error', error_code: 'audio_processing_failed' },
        { done: true },
    ];
    await page.route('**/upload', route => route.fulfill({
        contentType: 'text/event-stream',
        body: events.map(event => 'data: ' + JSON.stringify(event) + '\n\n').join(''),
    }));
    await page.locator('#fileInput').setInputFiles([recording('first.wav'), recording('next.wav')]);
    await page.locator('#uploadBtn').click();
    const result = page.locator('#results article');
    await expect(result).toHaveCount(1);
    await expect(result).toContainText('could not save the edited text');
    await expect(page.locator('#fileList .file-name')).toHaveText(['next.wav']);
    await expect(page.locator('#uploadFeedback')).toContainText('interrupted');
});

test('a legacy transcript opens even alongside a damaged history entry', async ({ page, reload }) => {
    await openWorkspace(page);
    await page.locator('#fileInput').setInputFiles(recording('archive.wav', 'from the archive'));
    await page.locator('#uploadBtn').click();
    await expect(page.locator('#results .result-output')).toHaveCount(2);
    await page.evaluate(() => {
        const [saved] = JSON.parse(localStorage.getItem('transcriptionHistory'));
        localStorage.setItem('transcriptionHistory', JSON.stringify([
            { filename: 'incomplete.wav', status: 'success', transcript_file: { invalid: true } },
            { filename: 'archive.wav', status: 'success', engine: 23, transcribed_file: saved.transcript_file, transcribed_display: 42 },
            { filename: 'rejected.xyz', status: 'error', error_code: 'unsupported_format',
                error_details: { extension: '.xyz', allowed_extensions: ['wav', null] } },
        ]));
    });
    await reload();
    await expect(page.locator('#results article').filter({ hasText: 'rejected.xyz' })).toContainText('Allowed formats: .wav');
    const archive = page.getByRole('link', { name: /Open.*Original transcript.*archive\.wav/ });
    const popup = page.waitForEvent('popup');
    await archive.click();
    const preview = await popup;
    await expect(preview.locator('body')).toHaveText('from the archive');
    await preview.close();
    await expect(page.locator('#results article').filter({ hasText: 'incomplete.wav' }).getByRole('link')).toHaveCount(0);
    await page.locator('#fileInput').setInputFiles(recording('next.wav'));
    await expect(page.locator('#uploadBtn')).toBeEnabled();
});

test('failed editing preserves the original result and explains the partial outcome', async ({ page, reload }) => {
    await openWorkspace(page);
    await page.locator('#fileInput').setInputFiles(recording('call.wav', 'editing unavailable'));
    await page.locator('#uploadBtn').click();
    const result = page.locator('#results article');
    await expect(result).toContainText('Your transcript is saved');
    await expect(result.getByRole('group', { name: 'Original transcript' }).getByRole('link')).toHaveCount(3);
    await expect(result.getByRole('group', { name: 'Edited text' })).toHaveCount(0);
    await expect(page.locator('#fileList .file-item')).toHaveCount(0);
    await reload();
    await expect(result.getByRole('link')).toHaveCount(3);
    await assertAccessible(page);
});

test('interrupted stream keeps the completed result and leaves only the unconfirmed file queued', async ({ page, reload }) => {
    await openWorkspace(page);
    await page.route('**/upload', route => route.continue({
        headers: { ...route.request().headers(), 'X-Fixture-Stream': 'first-only' },
    }));
    await page.locator('#fileInput').setInputFiles([recording('first.wav'), recording('second.wav')]);
    await page.locator('#uploadBtn').click();
    await expect(page.locator('#uploadFeedback')).toContainText('interrupted');
    await expect(page.locator('#fileList .file-name')).toHaveText(['second.wav']);
    await expect(page.locator('#uploadBtn')).toBeEnabled();
    await expect(page.locator('#results article')).toHaveCount(1);
    await reload();
    await expect(page.locator('#results')).toContainText('first.wav');
});

test('connection reset before any response leaves the recording available for retry', async ({ page }) => {
    await openWorkspace(page);
    await page.route('**/upload', route => route.abort('connectionreset'));
    await page.locator('#fileInput').setInputFiles(recording('retry.wav'));
    await page.locator('#uploadBtn').click();
    await expect(page.locator('#uploadFeedback')).toContainText('interrupted');
    await expect(page.locator('#fileList')).toContainText('retry.wav');
    await expect(page.locator('#uploadBtn')).toBeEnabled();
    await expect(page.locator('#results article')).toHaveCount(0);
});

test('a missing API key disables submission and leaves an actionable status beside the form', async ({ page }) => {
    await page.route('**/health', route => route.fulfill({ json: {
        status: 'warning', openai_configured: false, whisper_available: false,
    } }));
    await openWorkspace(page);
    await page.locator('#fileInput').setInputFiles(recording('sample.wav'));
    await expect(page.locator('#uploadBtn')).toBeDisabled();
    await expect(page.locator('#uploadFeedback')).toContainText('OPENAI_API_KEY');
    await page.locator('summary').click();
    await expect(page.locator('#healthSummary')).toContainText('restart');
    await expect(page.getByRole('radio', { name: /Whisper/ })).toBeDisabled();
});

test('dropping a batch twice processes each file once and preserves both success and per-file errors', async ({ page }) => {
    await openWorkspace(page);
    const transfer = await page.evaluateHandle(() => {
        const data = new DataTransfer();
        data.items.add(new File(['fixture recording: '], 'silence.wav'));
        data.items.add(new File(['fixture recording: conference'], 'meeting.wav'));
        return data;
    });
    const dropArea = page.locator('#uploadArea');
    await dropArea.dispatchEvent('dragover', { dataTransfer: transfer });
    await dropArea.dispatchEvent('drop', { dataTransfer: transfer });
    await dropArea.dispatchEvent('drop', { dataTransfer: transfer });
    await expect(page.locator('#fileList .file-name')).toHaveText(['silence.wav', 'meeting.wav']);
    await page.locator('#uploadBtn').click();
    await expect(page.locator('#uploadFeedback')).toContainText('1 of 2');
    const silence = page.locator('#results article').filter({ hasText: 'silence.wav' });
    const meeting = page.locator('#results article').filter({ hasText: 'meeting.wav' });
    await expect(silence).toContainText('No speech');
    await expect(silence.getByRole('link')).toHaveCount(0);
    await expect(meeting.getByRole('group')).toHaveCount(2);
    await expect(page.locator('#results article')).toHaveCount(2);
});

test('enforces the batch limit locally and explains a server-side multipart limit', async ({ page }) => {
    await openWorkspace(page);
    const submit = page.locator('#uploadBtn');
    const picker = page.locator('#fileInput');
    const limit = await page.evaluate(() => window.APP_CONFIG.maxContentLengthBytes);
    await picker.setInputFiles({ ...recording('full.wav'), buffer: Buffer.alloc(limit) });
    await picker.setInputFiles(recording('extra.wav'));
    await expect(submit).toBeDisabled();
    await expect(page.locator('#uploadFeedback')).toContainText('exceeds');
    await page.getByRole('button', { name: /Remove.*extra.wav/ }).click();
    await expect(submit).toBeEnabled();
    // The file alone fits. The multipart headers tip the actual request over.
    const response = page.waitForResponse(res => new URL(res.url()).pathname === '/upload');
    await submit.click();
    expect((await response).status()).toBe(413);
    await expect(page.locator('#uploadFeedback')).toContainText('exceeds');
    await expect(page.locator('#fileList .file-name')).toHaveText(['full.wav']);
});

test('selects available Whisper and associates the resulting transcript with that engine', async ({ page }) => {
    await openWorkspace(page);
    const whisper = page.getByRole('radio', { name: /Whisper/ });
    await expect(whisper).toBeEnabled();
    await whisper.check();
    await page.locator('#fileInput').setInputFiles(recording('conversation.wav'));
    await page.locator('#uploadBtn').click();
    const result = page.locator('#results article');
    await expect(result).toContainText('Whisper');
    await expect(result.getByRole('group')).toHaveCount(2);
});
