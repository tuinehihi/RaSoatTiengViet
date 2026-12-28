// Run with Node.js; no browser or network is required for these helper tests.
const assert = require('node:assert/strict');
const vm = require('node:vm');
const fs = require('node:fs');
const path = require('node:path');
const ctx = vm.createContext({window: {addEventListener() {}}, document: {}});
vm.runInContext(fs.readFileSync(path.join(__dirname, '../ui/ui.js'), 'utf8'), ctx);
const checks = [
  ['word', {paragraph: 1, anchor: 0, can_navigate: true}, true],
  ['file', {paragraph: 1, anchor: 0, filepath: 'C:/x.DOCX', can_navigate: true}, true],
  ['file', {paragraph: 1, anchor: 0, filepath: 'C:/x.docm'}, true],
  ['file', {paragraph: 1, anchor: 0, filepath: 'C:/x.pdf'}, false],
  ['file', {paragraph: 1, anchor: 0}, false],
  ['word', {paragraph: 1, anchor: -1}, false],
  ['word', {paragraph: 1, anchor: 0, can_navigate: false}, false],
  ['word', {paragraph: null, anchor: 0}, false]
];
for (const [mode, row, expected] of checks) {
  ctx.testRow = row;
  vm.runInContext(`latest = {mode: ${JSON.stringify(mode)}}`, ctx);
  assert.equal(vm.runInContext('canNavigate(testRow)', ctx), expected);
}
// Dấu cách thừa có hai vế giống nhau nhưng vẫn áp dụng được / Extra spaces apply although both sides match.
for (const [kind, expected] of [['trinh_bay', true], ['chinh_ta', false]]) {
  ctx.testRow = {paragraph: 1, anchor: 0, can_navigate: true, issue_id: 'x', kind, original: 'a b', suggestion: 'a b'};
  vm.runInContext('latest = {mode: "word"}', ctx);
  assert.equal(vm.runInContext('canApply(testRow)', ctx), expected);
}
console.log(`${checks.length}/${checks.length} UI navigation eligibility tests passed`);
