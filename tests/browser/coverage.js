// V8 returns nested UTF-16 source ranges. Child ranges override their parent,
// including uncalled callbacks inside a function that did run.
const attachmentPrefix = 'browser-js-coverage:';

async function attachCoverage(page, testInfo, origin) {
    for (const entry of await page.coverage.stopJSCoverage()) {
        if (!entry.url.startsWith(origin + '/static/js/') || !entry.source) continue;
        const pathname = new URL(entry.url).pathname;
        const mask = Buffer.alloc(entry.source.length);
        const ranges = entry.functions.flatMap(fn => fn.ranges);
        ranges.sort((a, b) => (b.endOffset - b.startOffset) - (a.endOffset - a.startOffset));
        for (const { count, startOffset, endOffset } of ranges) {
            mask.fill(Number(count > 0), startOffset, endOffset);
        }
        await testInfo.attach(attachmentPrefix + pathname, { body: mask, contentType: 'application/octet-stream' });
    }
}

class CoverageReporter {
    constructor() {
        this.files = new Map();
    }

    onTestEnd(test, result) {
        for (const { name, body } of result.attachments) {
            if (!name.startsWith(attachmentPrefix) || !body) continue;
            const file = name.slice(attachmentPrefix.length);
            const previous = this.files.get(file);
            if (!previous) {
                this.files.set(file, Buffer.from(body));
            } else {
                for (let i = 0; i < body.length; i++) previous[i] |= body[i];
            }
        }
    }

    onEnd() {
        console.log('Chromium V8 executed source ranges (UTF-16 code units)');
        for (const [file, mask] of this.files) {
            const covered = mask.reduce((sum, value) => sum + value, 0);
            console.log(file + ' ' + (100 * covered / mask.length).toFixed(1) + '% (' + covered + '/' + mask.length + ')');
        }
    }
}

module.exports = CoverageReporter;
module.exports.attachCoverage = attachCoverage;
