// @ts-check
import { defineConfig } from 'astro/config';
import starlight from '@astrojs/starlight';
import tailwindcss from '@tailwindcss/vite';

const site = 'https://mcp-tool-shop-org.github.io';
const base = '/armature';
const basePrefix = base.endsWith('/') ? base : `${base}/`;
const siteRoot = new URL(basePrefix, site).href;

// https://astro.build/config
export default defineConfig({
  site,
  base,
  integrations: [
    starlight({
      title: 'armature',
      logo: {
        src: './public/favicon.svg',
        alt: '',
      },
      description: 'You block the shot. The model shoots it. — the handbook.',
      editLink: {
        baseUrl: 'https://github.com/mcp-tool-shop-org/armature/edit/main/site/',
      },
      social: [
        { icon: 'github', label: 'GitHub', href: 'https://github.com/mcp-tool-shop-org/armature' },
      ],
      // NOT anchor's/facet's shape. Starlight 0.39.0 REMOVED the
      // `{ label, autogenerate }` shorthand those repos use; on 0.41 it is a
      // hard config error, not a deprecation warning. The autogenerate config
      // now has to sit inside an `items` array.
      sidebar: [
        { label: '← Armature Home', link: '/' },
        {
          label: 'Handbook',
          items: [{ autogenerate: { directory: 'handbook' } }],
        },
        {
          label: 'Tools shelf (80)',
          link: 'https://github.com/mcp-tool-shop-org/armature/blob/main/docs/tools.md',
          attrs: { target: '_blank', rel: 'noopener' },
        },
        {
          label: 'Packages',
          items: [
            {
              label: 'PyPI · armature-studio',
              link: 'https://pypi.org/project/armature-studio/',
            },
            {
              label: 'npm · @mcptoolshop/armature-studio',
              link: 'https://www.npmjs.com/package/@mcptoolshop/armature-studio',
            },
          ],
        },
      ],
      components: {
        PageTitle: './src/components/PageTitle.astro',
        TwoColumnContent: './src/components/TwoColumnContent.astro',
      },
      // The org-wide /favicon.svg 404 has a single cause, found 2026-08-10:
      // site-theme's BaseLayout.astro HARDCODES `<link rel="icon" href="{base}favicon.svg">`
      // with no prop and no head slot, so every repo on the theme points at a file
      // none of them ship. The fix is to ship one — see site/public/favicon.svg,
      // a purpose-drawn simplification of the mark (a 1300px wire render cannot be
      // downscaled to 32px; it turns to mush, measured).
      favicon: '/favicon.svg',
      head: [
        { tag: 'meta', attrs: { property: 'og:image', content: `${siteRoot}og-card.png` } },
        { tag: 'meta', attrs: { property: 'og:image:width', content: '1200' } },
        { tag: 'meta', attrs: { property: 'og:image:height', content: '630' } },
        {
          tag: 'meta',
          attrs: {
            property: 'og:image:alt',
            content: 'armature — Image-to-video with a GLB instead of an image. You block the shot. The model shoots it.',
          },
        },
        { tag: 'meta', attrs: { name: 'twitter:card', content: 'summary_large_image' } },
        { tag: 'meta', attrs: { name: 'twitter:image', content: `${siteRoot}og-card.png` } },
        {
          tag: 'meta',
          attrs: {
            name: 'twitter:image:alt',
            content: 'armature — Image-to-video with a GLB instead of an image. You block the shot. The model shoots it.',
          },
        },
        { tag: 'meta', attrs: { name: 'theme-color', media: '(prefers-color-scheme: dark)', content: '#09090b' } },
        { tag: 'meta', attrs: { name: 'theme-color', media: '(prefers-color-scheme: light)', content: '#fafafa' } },
        { tag: 'link', attrs: { rel: 'sitemap', href: `${basePrefix}sitemap-index.xml` } },
        { tag: 'link', attrs: { rel: 'icon', href: `${basePrefix}favicon.ico`, sizes: '16x16 32x32 48x48 64x64' } },
        { tag: 'link', attrs: { rel: 'icon', type: 'image/png', sizes: '32x32', href: `${basePrefix}favicon-32.png` } },
        { tag: 'link', attrs: { rel: 'icon', type: 'image/png', sizes: '64x64', href: `${basePrefix}favicon-64.png` } },
        { tag: 'link', attrs: { rel: 'apple-touch-icon', href: `${basePrefix}apple-touch-icon.png` } },
        { tag: 'link', attrs: { rel: 'manifest', href: `${basePrefix}site.webmanifest` } },
      ],
      customCss: ['./src/styles/starlight-custom.css'],
      disable404Route: true,
    }),
  ],
  vite: {
    plugins: [tailwindcss()],
  },
});
