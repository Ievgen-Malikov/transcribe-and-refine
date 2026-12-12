const { test: base, expect } = require('@playwright/test');

const { attachCoverage } = require('./coverage');

const test = base.extend({
    reload: async ({ page, baseURL }, use, testInfo) => {
        await use(async () => {
            // Capture the outgoing execution context before Chromium discards it.
            if (process.env.BROWSER_COVERAGE === '1') {
                await attachCoverage(page, testInfo, baseURL);
                await page.coverage.startJSCoverage();
            }
            await page.reload();
        });
    },
    page: async ({ page, context, baseURL }, use, testInfo) => {
        const errors = [];
        const collectCoverage = process.env.BROWSER_COVERAGE === '1';
        page.on('pageerror', error => errors.push(error.message));
        await context.route('**/*', async route => {
            if (new URL(route.request().url()).origin !== baseURL) {
                errors.push('Unexpected external request: ' + route.request().url());
                await route.abort();
            } else {
                await route.fallback();
            }
        });
        if (collectCoverage) await page.coverage.startJSCoverage();
        await use(page);
        if (collectCoverage) await attachCoverage(page, testInfo, baseURL);
        expect(errors).toEqual([]);
    },
});

function recording(name, transcript = 'sample speech') {
    return { name, mimeType: 'audio/wav', buffer: Buffer.from('fixture recording: ' + transcript) };
}

async function openWorkspace(page) {
    await page.goto('/');
    await expect(page.locator('#healthBadge')).toHaveClass(/\b(ok|warning|error)\b/);
}

async function assertAccessible(page) {
    await page.addScriptTag({ path: require.resolve('axe-core/axe.min.js') });
    const violations = await page.evaluate(async () => {
        const result = await window.axe.run(document, { runOnly: {
            type: 'tag', values: ['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa'],
        } });
        return result.violations.map(issue => ({ id: issue.id, elements: issue.nodes.map(node => node.target) }));
    });
    expect(violations).toEqual([]);
}

module.exports = { test, expect, recording, openWorkspace, assertAccessible };
