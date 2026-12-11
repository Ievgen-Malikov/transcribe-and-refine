const { test, expect, recording, openWorkspace, assertAccessible } = require('./fixtures');

test('a failed health check keeps the configured Whisper choice until installation is known', async ({ page, reload }) => {
    // Apply the instance's default before the workspace module reads its public configuration.
    await page.route('**/static/js/index.js*', async route => {
        // The browser's preload scanner can request this module before the inline config has run.
        await page.waitForFunction(() => Boolean(window.APP_CONFIG));
        await page.evaluate(() => { window.APP_CONFIG.defaultEngine = 'whisper'; });
        await route.continue();
    });
    let finishCheck;
    const pending = new Promise(resolve => { finishCheck = resolve; });
    await page.route('**/health', async route => {
        await pending;
        await route.abort('connectionreset');
    });
    await page.goto('/');
    const whisper = page.getByRole('radio', { name: /Whisper/ });
    try {
        await expect(whisper).toBeChecked();
        await expect(whisper).toBeDisabled();
        await expect(whisper).toHaveAccessibleName(/Checking/);
    } finally {
        finishCheck();
    }
    await expect(page.locator('#healthBadge')).toHaveClass(/error/);
    await expect(whisper).toBeChecked();
    await expect(whisper).toBeDisabled();
    await expect(whisper).toHaveAccessibleName(/Unknown/);
    await page.locator('#fileInput').setInputFiles(recording('ready.wav'));
    await expect(page.locator('#uploadBtn')).toBeDisabled();

    await page.unroute('**/health');
    await page.route('**/health', route => route.fulfill({ json: {
        status: 'ok', openai_configured: true, whisper_available: false,
    } }));
    await reload();
    await expect(whisper).toBeDisabled();
    await expect(whisper).toHaveAccessibleName(/Not installed/);
    await expect(page.getByRole('radio', { name: /Vosk/ })).toBeChecked();
});

test('the language selector and engine cards align even when their labels wrap', async ({ page }) => {
    await page.route('**/health', route => route.fulfill({ json: {
        status: 'warning', openai_configured: false, whisper_available: false,
    } }));
    await openWorkspace(page);
    for (const width of [1440, 1024, 390, 320]) {
        await page.setViewportSize({ width, height: 800 });
        for (const locale of ['ru', 'de', 'fr', 'es', 'zh', 'en']) {
            await page.locator('#uiLanguageMenuToggle').click();
            await page.locator('[data-language-code="' + locale + '"]').click();
            await expect(page.locator('html')).toHaveAttribute('lang', locale);
            const heading = await page.locator('#settingsTitle').boundingBox();
            const status = await page.locator('.health summary').boundingBox();
            expect(status.x >= heading.x + heading.width || status.y >= heading.y + heading.height,
                'status collides with the heading in ' + locale + ' at ' + width).toBe(true);
            const language = await page.getByRole('combobox').boundingBox();
            for (const engine of await page.locator('.choice-card').all()) {
                const card = await engine.boundingBox();
                expect(Math.abs(language.height - card.height), locale + ' at ' + width).toBeLessThan(1);
                if (width >= 1024) expect(Math.abs(language.y - card.y)).toBeLessThan(1);
            }
        }
    }
});

test('the narrow layout works in every language and keeps the recording language independent', async ({ page }) => {
    await page.setViewportSize({ width: 320, height: 740 });
    await openWorkspace(page);
    const spoken = page.getByRole('combobox');
    await spoken.selectOption('de');
    for (const locale of ['ru', 'fr', 'es', 'de', 'zh', 'en']) {
        await page.locator('#uiLanguageMenuToggle').click();
        await page.locator('[data-language-code="' + locale + '"]').click();
        await expect(page.locator('html')).toHaveAttribute('lang', locale);
        await expect(spoken).toHaveValue('de');
        await expect(page.locator('#uiLanguageMenuToggle')).toBeInViewport({ ratio: 1 });
        expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(320);
    }
});

test.describe('mobile upload queue', () => {
    test.use({ viewport: { width: 360, height: 800 }, isMobile: true, hasTouch: true, locale: 'ru-RU' });

    test('adds and removes recordings, preserves literal names, and rejects unsupported files', async ({ page }) => {
        await openWorkspace(page);
        await expect(page.locator('html')).toHaveAttribute('lang', 'ru');
        await expect(page.getByRole('combobox')).toHaveValue('en');
        const longName = 'Interview-'.repeat(18) + '<em>dialog.MP4';
        const picker = page.locator('#fileInput');
        const queueRegion = page.getByRole('list', { name: /В очереди/ });
        await expect(queueRegion).toBeHidden();
        await picker.setInputFiles(recording(longName));
        await picker.setInputFiles(recording('second.wav'));
        await expect(queueRegion).toHaveAccessibleName('В очереди · 2');
        await expect(queueRegion.getByRole('listitem')).toHaveCount(2);
        const queue = page.locator('#fileList');
        await expect(queue.locator('.file-name')).toHaveText([longName, 'second.wav']);
        await expect(queue.locator('em')).toHaveCount(0);
        await picker.setInputFiles(recording('not-audio.txt'));
        await expect(page.locator('#uploadFeedback')).toContainText('not-audio.txt');
        await expect(queue.getByRole('button')).toHaveCount(2);
        await queue.getByRole('button', { name: /second.wav/ }).click();
        await expect(queueRegion).toHaveAccessibleName('В очереди · 1');
        await expect(queue.locator('.file-name')).toHaveText([longName]);
        expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(360);
        await queue.getByRole('button').click();
        await expect(queueRegion).toBeHidden();
        await expect(page.locator('#uploadBtn')).toBeDisabled();
        await expect(page.locator('#uploadArea')).toBeFocused();
        await assertAccessible(page);
    });
});

test('keyboard language menu and dark appearance meet automated accessibility checks', async ({ page }) => {
    await page.emulateMedia({ colorScheme: 'dark', reducedMotion: 'reduce' });
    await openWorkspace(page);
    const toggle = page.locator('#uiLanguageMenuToggle');
    await toggle.focus();
    await page.keyboard.press('Enter');
    await expect(toggle).toHaveAttribute('aria-expanded', 'true');
    await page.keyboard.press('Escape');
    await expect(toggle).toHaveAttribute('aria-expanded', 'false');
    await expect(toggle).toBeFocused();
    await page.locator('summary').click();
    await expect(page.locator('#cloudRefinerStatus')).toBeVisible();
    await assertAccessible(page);
});
