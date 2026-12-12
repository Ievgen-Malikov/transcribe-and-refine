# Browser tests

These Playwright tests open the Flask interface in headless Chromium. The fixture
server uses the production upload, streaming and download routes. A small
recognizer reads synthetic text fixtures and a local editor generates predetermined
output. The suite works without a real API key or speech model. Browser requests
to external origins fail the tests.

Use Python 3.10 or newer and Node.js 24. From the repository root, activate the
Python virtual environment you use for this project, then run:

```sh
python -m pip install -r requirements.txt
cd tests/browser
npm ci --ignore-scripts
npx --no-install playwright install chromium
npm test
```

On a fresh Linux machine, use `playwright install --with-deps chromium` instead
to install the operating system libraries Chromium needs. The test server listens
on loopback port 58742 and uses temporary upload and result directories. To select
another free port on macOS or Linux, run `BROWSER_TEST_PORT=58743 npm test`.
Playwright refuses to reuse an existing server.

The flow tests open plain-text previews in a new tab and check the contents of TXT and Markdown downloads for both versions. They also cover legacy history, recovery from failed editing and an
interrupted response, the busy state, error messages and history across page
reloads. The interface tests exercise the keyboard, mobile file selection, long
filenames, all interface languages, saved language preferences, and automated WCAG A/AA checks with axe.
Run one test by name with `npm test -- -g "interrupted stream"` or watch a test
in a visible browser with `npm test -- --headed`. GitHub Actions runs the same
suite on Linux for pushes and pull requests.

To include a Chromium V8 report for the application's JavaScript, run
`BROWSER_COVERAGE=1 npm test`. It measures the union of executed source
ranges across browsers and navigations in this run, in UTF-16 code units.
This measurement includes whitespace within ranges and differs from line,
statement and branch coverage.
