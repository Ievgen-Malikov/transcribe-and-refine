const { defineConfig } = require('@playwright/test');

const port = Number(process.env.BROWSER_TEST_PORT || 58742);
const baseURL = 'http://127.0.0.1:' + port;

module.exports = defineConfig({
    testDir: __dirname,
    testMatch: '**/*.spec.js',
    forbidOnly: Boolean(process.env.CI),
    reporter: process.env.BROWSER_COVERAGE === '1' ? [['list'], ['./coverage.js']] : 'list',
    use: { baseURL, locale: 'en-US', viewport: { width: 1440, height: 900 } },
    webServer: {
        command: 'python fixture_server.py',
        cwd: __dirname,
        env: { BROWSER_TEST_PORT: String(port) },
        url: baseURL + '/health',
        reuseExistingServer: false,
        gracefulShutdown: { signal: 'SIGINT', timeout: 3000 },
    },
});
