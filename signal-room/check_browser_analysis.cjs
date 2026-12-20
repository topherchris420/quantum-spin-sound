// Run the exact inline engine shipped in the file, without a browser or DOM.
const {readFileSync} = require('node:fs');
const {join} = require('node:path');
const vm = require('node:vm');
const html = readFileSync(join(__dirname,'Try Signal Room.html'),'utf8');
const marker = html.match(/<script id="signal-analysis">([\s\S]*?)<\/script>/);
if (!marker) throw Error('No inline Signal Room analysis engine');
const analyze = vm.runInNewContext(marker[1] + '\nsignalAnalysis.analyze', {}, {timeout: 2000});
const windows = JSON.parse(readFileSync(0,'utf8'));
process.stdout.write(JSON.stringify(windows.map(({a,b})=>analyze(a,b))));
