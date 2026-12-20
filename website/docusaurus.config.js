const {themes} = require('prism-react-renderer');

module.exports = {
  title: 'LaraBind',
  tagline: 'Call Rust and Go from PHP in one process',
  url: 'https://larabind.invalid',
  baseUrl: '/',
  trailingSlash: true,
  favicon: 'img/mark.svg',
  onBrokenLinks: 'throw',
  markdown: {hooks: {onBrokenMarkdownLinks: 'throw', onBrokenMarkdownImages: 'throw'}},
  presets: [['classic', {
    docs: {routeBasePath: '/', sidebarPath: require.resolve('./sidebars.js')},
    blog: false,
    sitemap: false,
    theme: {customCss: require.resolve('./src/css/custom.css')},
  }]],
  themeConfig: {
    navbar: {
      title: 'LaraBind',
      logo: {src:'img/mark.svg', alt:''},
      items: [
        {to:'/', label:'Guide', activeBaseRegex:'^/$', position:'left'},
        {to:'/laravel/', label:'Laravel', position:'left'},
        {to:'/reference/', label:'API reference', position:'left'},
        {to:'/compatibility/', label:'Pre-release', position:'right',className:'release-label'},
      ],
    },
    prism: {theme:themes.github, darkTheme:themes.vsDark, additionalLanguages:['php','bash','ini']},
    docs: {sidebar:{hideable:true}},
  },
};
