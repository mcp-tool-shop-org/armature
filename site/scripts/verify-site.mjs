#!/usr/bin/env node
/**
 * Post-build static HTML and internal link verifier for site/dist/.
 *
 * Uses pure linear indexOf scanning (zero HTML-filtering regexes) to skip
 * comments, <script>, and <style> blocks, verify required build artifacts,
 * and resolve every internal href/src/fragment link against site/dist/.
 */

import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const SCRIPT_DIR = path.dirname(fileURLToPath(import.meta.url));
const SITE_DIR = path.resolve(SCRIPT_DIR, '..');
const DIST_DIR = path.join(SITE_DIR, 'dist');
const BASE_PATH = '/armature';
const BASE_PREFIX = `${BASE_PATH}/`;

const REQUIRED_FILES = [
  'index.html',
  '404.html',
  'sitemap-index.xml',
  'robots.txt',
  'favicon.svg',
  'favicon.ico',
  'og-card.png',
  'site.webmanifest',
  path.join('handbook', 'index.html'),
];

const EXTERNAL_SCHEMES = [
  'http://',
  'https://',
  'mailto:',
  'tel:',
  'data:',
  'javascript:',
  'blob:',
  '//',
];

function collectHtmlFiles(dir, out = []) {
  for (const entry of fs.readdirSync(dir, { withFileTypes: true })) {
    const full = path.join(dir, entry.name);
    if (entry.isDirectory()) {
      collectHtmlFiles(full, out);
    } else if (entry.isFile() && entry.name.toLowerCase().endsWith('.html')) {
      out.push(full);
    }
  }
  return out;
}

function isWhitespace(ch) {
  return ch === ' ' || ch === '\t' || ch === '\n' || ch === '\r' || ch === '\f';
}

function isNameChar(ch) {
  const code = ch.charCodeAt(0);
  return (
    (code >= 48 && code <= 57) || // 0-9
    (code >= 65 && code <= 90) || // A-Z
    (code >= 97 && code <= 122) || // a-z
    ch === '-' ||
    ch === '_' ||
    ch === ':' ||
    ch === '.'
  );
}

/**
 * Find the end of a raw-text element (<script> or <style>) starting after its
 * opening '>' using linear indexOf scans (no regexes).
 */
function findRawTextEnd(lowerHtml, startPos, tagName) {
  const needle = `</${tagName}`;
  let pos = startPos;
  while (pos < lowerHtml.length) {
    const closeStart = lowerHtml.indexOf(needle, pos);
    if (closeStart === -1) {
      return lowerHtml.length;
    }
    const afterName = closeStart + needle.length;
    if (afterName >= lowerHtml.length) {
      return lowerHtml.length;
    }
    const nextCh = lowerHtml[afterName];
    if (nextCh === '>' || isWhitespace(nextCh) || nextCh === '/') {
      const closeGt = lowerHtml.indexOf('>', afterName);
      return closeGt === -1 ? lowerHtml.length : closeGt + 1;
    }
    pos = afterName;
  }
  return lowerHtml.length;
}

/**
 * Single-pass linear HTML scanner extracting title presence, element ids, and
 * href/src link targets while skipping HTML comments, <script>, and <style>.
 */
function scanHtml(html) {
  const lower = html.toLowerCase();
  const len = html.length;
  const ids = new Set();
  const links = [];
  let hasTitle = false;
  let pos = 0;

  while (pos < len) {
    const lt = html.indexOf('<', pos);
    if (lt === -1) {
      break;
    }

    // Comment: <!-- ... -->
    if (html.startsWith('<!--', lt)) {
      const endComment = html.indexOf('-->', lt + 4);
      pos = endComment === -1 ? len : endComment + 3;
      continue;
    }

    // Declaration or processing instruction: <! ... > or <? ... ?>
    const next = html[lt + 1];
    if (next === '!' || next === '?') {
      const endDecl = html.indexOf('>', lt + 2);
      pos = endDecl === -1 ? len : endDecl + 1;
      continue;
    }

    // Closing tag: </...>
    if (next === '/') {
      const endClose = html.indexOf('>', lt + 2);
      pos = endClose === -1 ? len : endClose + 1;
      continue;
    }

    // Opening tag name
    let nameStart = lt + 1;
    let nameEnd = nameStart;
    while (nameEnd < len && isNameChar(html[nameEnd])) {
      nameEnd += 1;
    }
    if (nameEnd === nameStart) {
      pos = lt + 1;
      continue;
    }
    const tagName = lower.slice(nameStart, nameEnd);

    // Parse attributes in a linear loop until '>'
    let cur = nameEnd;
    let selfClosing = false;
    while (cur < len) {
      while (cur < len && isWhitespace(html[cur])) {
        cur += 1;
      }
      if (cur >= len) {
        break;
      }
      if (html[cur] === '>') {
        cur += 1;
        break;
      }
      if (html[cur] === '/') {
        selfClosing = true;
        cur += 1;
        continue;
      }

      const attrStart = cur;
      while (
        cur < len &&
        !isWhitespace(html[cur]) &&
        html[cur] !== '=' &&
        html[cur] !== '>' &&
        html[cur] !== '/'
      ) {
        cur += 1;
      }
      const attrName = lower.slice(attrStart, cur);

      while (cur < len && isWhitespace(html[cur])) {
        cur += 1;
      }

      let attrValue = null;
      if (cur < len && html[cur] === '=') {
        cur += 1;
        while (cur < len && isWhitespace(html[cur])) {
          cur += 1;
        }
        if (cur < len && (html[cur] === '"' || html[cur] === "'")) {
          const quote = html[cur];
          const valStart = cur + 1;
          const valEnd = html.indexOf(quote, valStart);
          if (valEnd === -1) {
            attrValue = html.slice(valStart);
            cur = len;
          } else {
            attrValue = html.slice(valStart, valEnd);
            cur = valEnd + 1;
          }
        } else {
          const valStart = cur;
          while (cur < len && !isWhitespace(html[cur]) && html[cur] !== '>') {
            cur += 1;
          }
          attrValue = html.slice(valStart, cur);
        }
      }

      if (attrValue !== null) {
        if (attrName === 'id' && attrValue.length > 0) {
          ids.add(attrValue);
        } else if (attrName === 'href' || attrName === 'src') {
          links.push({ tag: tagName, attr: attrName, value: attrValue });
        }
      }
    }

    if (tagName === 'title' && !selfClosing) {
      const titleEnd = lower.indexOf('</title', cur);
      if (titleEnd !== -1 && html.slice(cur, titleEnd).trim().length > 0) {
        hasTitle = true;
      }
    }

    if (!selfClosing && (tagName === 'script' || tagName === 'style')) {
      pos = findRawTextEnd(lower, cur, tagName);
    } else {
      pos = cur;
    }
  }

  return { ids, links, hasTitle };
}

function isExternalLink(raw) {
  const lower = raw.trim().toLowerCase();
  if (!lower) {
    return true;
  }
  return EXTERNAL_SCHEMES.some((prefix) => lower.startsWith(prefix));
}

function resolveDistTarget(sourceFile, rawValue) {
  const trimmed = rawValue.trim();
  const hashIdx = trimmed.indexOf('#');
  const beforeHash = hashIdx === -1 ? trimmed : trimmed.slice(0, hashIdx);
  const fragment = hashIdx === -1 ? '' : trimmed.slice(hashIdx + 1);
  const queryIdx = beforeHash.indexOf('?');
  const rawPath = queryIdx === -1 ? beforeHash : beforeHash.slice(0, queryIdx);

  if (rawPath === '') {
    return { targetFile: sourceFile, fragment, error: null };
  }

  let decodedPath;
  try {
    decodedPath = decodeURIComponent(rawPath);
  } catch {
    return { targetFile: null, fragment, error: 'malformed percent-encoding' };
  }

  let candidate;
  if (decodedPath.startsWith('/')) {
    if (decodedPath === BASE_PATH) {
      candidate = DIST_DIR;
    } else if (decodedPath.startsWith(BASE_PREFIX)) {
      const rel = decodedPath.slice(BASE_PREFIX.length);
      candidate = path.resolve(DIST_DIR, rel);
    } else {
      return {
        targetFile: null,
        fragment,
        error: `root-relative path missing base prefix '${BASE_PREFIX}'`,
      };
    }
  } else {
    candidate = path.resolve(path.dirname(sourceFile), decodedPath);
  }

  const normalizedDist = path.resolve(DIST_DIR);
  if (
    candidate !== normalizedDist &&
    !candidate.startsWith(normalizedDist + path.sep)
  ) {
    return { targetFile: null, fragment, error: 'path escapes site/dist' };
  }

  if (fs.existsSync(candidate) && fs.statSync(candidate).isFile()) {
    return { targetFile: candidate, fragment, error: null };
  }
  const indexCandidate = path.join(candidate, 'index.html');
  if (fs.existsSync(indexCandidate) && fs.statSync(indexCandidate).isFile()) {
    return { targetFile: indexCandidate, fragment, error: null };
  }
  if (!candidate.toLowerCase().endsWith('.html')) {
    const htmlCandidate = `${candidate}.html`;
    if (fs.existsSync(htmlCandidate) && fs.statSync(htmlCandidate).isFile()) {
      return { targetFile: htmlCandidate, fragment, error: null };
    }
  }

  return { targetFile: null, fragment, error: 'target not found in site/dist' };
}

function main() {
  const failures = [];

  if (!fs.existsSync(DIST_DIR) || !fs.statSync(DIST_DIR).isDirectory()) {
    console.error(`SITE_VERIFY_FAIL: dist directory missing at ${DIST_DIR}`);
    process.exit(1);
  }

  for (const rel of REQUIRED_FILES) {
    const full = path.join(DIST_DIR, rel);
    if (!fs.existsSync(full) || !fs.statSync(full).isFile()) {
      failures.push(`missing required artifact: ${rel}`);
    }
  }

  const htmlFiles = collectHtmlFiles(DIST_DIR).sort();
  if (htmlFiles.length === 0) {
    failures.push('no HTML files generated under site/dist');
  }

  const parsedByFile = new Map();
  for (const file of htmlFiles) {
    const content = fs.readFileSync(file, 'utf8');
    const scanned = scanHtml(content);
    parsedByFile.set(path.resolve(file), scanned);
    if (!scanned.hasTitle) {
      failures.push(`${path.relative(DIST_DIR, file)}: missing non-empty <title>`);
    }
  }

  let checkedLinks = 0;
  for (const file of htmlFiles) {
    const relSource = path.relative(DIST_DIR, file).replace(/\\/g, '/');
    const { links } = parsedByFile.get(path.resolve(file));
    for (const { tag, attr, value } of links) {
      if (isExternalLink(value)) {
        continue;
      }
      checkedLinks += 1;
      const resolved = resolveDistTarget(file, value);
      if (resolved.error) {
        failures.push(`${relSource}: <${tag} ${attr}="${value}"> -> ${resolved.error}`);
        continue;
      }
      if (resolved.fragment) {
        const targetInfo = parsedByFile.get(path.resolve(resolved.targetFile));
        if (targetInfo && !targetInfo.ids.has(resolved.fragment)) {
          const decodedFrag = (() => {
            try {
              return decodeURIComponent(resolved.fragment);
            } catch {
              return resolved.fragment;
            }
          })();
          if (!targetInfo.ids.has(decodedFrag)) {
            const relTarget = path
              .relative(DIST_DIR, resolved.targetFile)
              .replace(/\\/g, '/');
            failures.push(
              `${relSource}: <${tag} ${attr}="${value}"> -> missing fragment #${resolved.fragment} in ${relTarget}`,
            );
          }
        }
      }
    }
  }

  if (failures.length > 0) {
    console.error(`SITE_VERIFY_FAIL: ${failures.length} issue(s) across ${htmlFiles.length} HTML files:`);
    for (const item of failures) {
      console.error(`  - ${item}`);
    }
    process.exit(1);
  }

  console.log(
    `SITE_VERIFY_OK: ${htmlFiles.length} HTML files, ${checkedLinks} internal links verified, 0 broken`,
  );
}

main();
