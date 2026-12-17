// The company's own certificates for n8n (ADR 0071, section 9). COMPANY_CERTIFICATES names one
// file, or holds its text. This checks it as platform-api's company_certificates.py does, and
// prints the path of a checked copy for NODE_EXTRA_CA_CERTS, which Node trusts on top of the public
// ones. Node itself only warns about a file it can't use, so start.sh stops n8n when this fails.
const { X509Certificate } = require('node:crypto');
const { mkdtempSync, readFileSync, writeFileSync } = require('node:fs');
const { tmpdir } = require('node:os');
const { join } = require('node:path');

const SETTING = 'COMPANY_CERTIFICATES';

function stop(words) {
  console.error(`n8n did not start. ${SETTING} ${words}`);
  process.exit(1);
}

function textOf(given) {
  if (given.includes('-----BEGIN')) return given;
  try {
    return readFileSync(given, 'utf8');
  } catch {
    // What was given may be a key pasted without its header, so it is never said.
    return stop(
      'isn’t a file that can be read. Give the full path of a PEM file, or its whole text, with each ' +
        '-----BEGIN CERTIFICATE----- line.',
    );
  }
}

function certificate(pem) {
  try {
    return new X509Certificate(pem);
  } catch {
    return null;
  }
}

// The team's own day, in the zone n8n runs on.
const timeZone = process.env.GENERIC_TIMEZONE || 'Asia/Singapore';
const day = (when) =>
  new Date(when).toLocaleDateString('en-GB', { timeZone, day: 'numeric', month: 'short', year: 'numeric' });
const text = textOf((process.env[SETTING] ?? '').trim());
if (text.includes('PRIVATE KEY-----')) stop('holds a private key. Give the certificates alone.');
const blocks = text.match(/-----BEGIN CERTIFICATE-----[^-]*-----END CERTIFICATE-----/g) ?? [];
const found = blocks.map(certificate);
if (!found.length || found.includes(null) || found.length !== text.split('-----BEGIN').length - 1) {
  stop(
    'holds no certificate, or one that can’t be read. Give a PEM file, whose certificates each start ' +
      'with -----BEGIN CERTIFICATE-----.',
  );
}
for (const one of found) {
  const name = one.subject.split('\n').reverse().join(',');
  if (!one.ca) {
    stop(`holds ${name}, which is one server’s certificate. Give the certificate of the authority that signed it.`);
  }
  // It vouches for nothing, so n8n starts. It stays in the copy, so that a call that needs it fails
  // with CERT_HAS_EXPIRED, which platform-api reads.
  if (Date.parse(one.validTo) <= Date.now()) {
    console.error(
      `The company certificate ${name} ended on ${day(one.validTo)}. Systems that still need it can’t be ` +
        `reached. Replace it in ${SETTING}.`,
    );
  }
}
const checked = join(mkdtempSync(join(tmpdir(), 'company-')), 'certificates.pem');
writeFileSync(checked, found.map(String).join(''));
console.log(checked);
