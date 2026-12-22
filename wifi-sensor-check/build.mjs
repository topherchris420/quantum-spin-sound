// Builds index.html, one file that works offline. Run: npm ci && npm run build
import {readFileSync, writeFileSync} from 'node:fs';
import {build} from 'esbuild';
const at = p => new URL(p, import.meta.url), read = p => readFileSync(at(p), 'utf8');
const {outputFiles: [scene]} = await build({entryPoints: [at('src/scene.js').pathname], bundle: true, minify: true, format: 'iife', globalName: 'Scenes', target: 'es2022', legalComments: 'none', write: false});
const font = readFileSync(at('node_modules/@fontsource-variable/familjen-grotesk/files/familjen-grotesk-latin-wght-normal.woff2')).toString('base64');
const safe = s => s.replace(/<\/script/gi, '<\\/script');
const parts = {style: read('src/style.css').replace('FONT', `data:font/woff2;base64,${font}`), engine: read('src/engine.js'), samples: read('samples.json'), scene: safe(scene.text), motion: read('src/motion.js'), app: read('src/app.js')};
const html = read('src/page.html').replace(/\{\{(\w+)\}\}/g, (_, k) => { if (!(k in parts)) throw new Error(`No part called ${k}`); return parts[k]; });
writeFileSync(at('index.html'), html); console.log(`index.html: ${Math.round(html.length / 1000)} KB`);
