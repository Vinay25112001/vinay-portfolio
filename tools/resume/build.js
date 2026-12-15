// Prints a resume to PDF, then checks it the way an applicant tracking system reads it: the extracted
// text must hold every section and contact detail, in order, with no stray characters from the icons.
// Two versions share the same facts: resume.html (systems engineering roles, the PDF the site links to)
// and resume-design.html (design, CFD and CAD roles). A change to a shared part goes into both.
//   NODE_PATH=<dir with playwright-core> node tools/resume/build.js                         the site's PDF
//   NODE_PATH=<dir with playwright-core> node tools/resume/build.js resume-design.html <out.pdf>
const path = require('path');
const { execFileSync } = require('child_process');
const { chromium } = require('playwright-core');
const here = __dirname;
const src = path.resolve(here, process.argv[2] || 'resume.html');
const out = path.resolve(process.argv[3] || path.join(here, '..', '..', 'Vinay_Kumar_Reddy_Sirigireddy_Resume.pdf'));
(async () => {
  const browser = await chromium.launch({ channel: 'chrome', args: ['--disable-gpu'] });
  const page = await browser.newPage();
  await page.goto('file://' + src, { waitUntil: 'networkidle' });
  await page.evaluate(() => document.fonts.ready);
  await page.pdf({ path: out, format: 'Letter', printBackground: true, preferCSSPageSize: true, tagged: true, outline: false });
  await browser.close();
  const text = execFileSync('pdftotext', ['-layout', out, '-'], { encoding: 'utf8' });
  const pages = execFileSync('pdfinfo', [out], { encoding: 'utf8' }).match(/Pages:\s+(\d+)/)[1];
  const need = ['Vinay Kumar Reddy Sirigireddy', 'sirigireddyvinaykumarreddy@gmail.com', '(937) 516-3412', 'linkedin.com/in/',
    'vinayreddy.me', 'SUMMARY', 'EDUCATION', 'SKILLS SUMMARY', 'EXPERIENCE', 'PROJECTS', 'PUBLICATIONS', 'CERTIFICATIONS'];
  const missing = need.filter(n => !text.includes(n));
  const odd = [...new Set(text.match(/[^\x09\x0a\x0c\x0d\x20-\x7e–•]/g) || [])];
  let at = -1, order = true;
  for (const h of ['SUMMARY', 'EDUCATION', 'SKILLS SUMMARY', 'EXPERIENCE', 'PROJECTS', 'PUBLICATIONS', 'CERTIFICATIONS']) { const k = text.indexOf(h); if (k < at) order = false; at = k; }
  console.log('pages', pages, '| missing', missing.length ? missing : 'none', '| unusual characters', odd.length ? odd : 'none', '| sections in order', order);
  process.exit(missing.length || odd.length || !order || pages > 2 ? 1 : 0);
})();
