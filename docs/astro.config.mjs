import { defineConfig } from 'astro/config'
import starlight from '@astrojs/starlight'

export default defineConfig({
  site: 'https://thefancyrobot.github.io',
  base: '/agent-studio/',
  integrations: [starlight({
    title: 'Agent Studio',
    favicon: '/switchback-teal.svg',
    social: [{ icon: 'github', label: 'GitHub', href: 'https://github.com/TheFancyRobot/agent-studio' }],
    editLink: { baseUrl: 'https://github.com/TheFancyRobot/agent-studio/edit/main/docs/' },
    sidebar: [
      { label: 'Start here', items: [{ slug: 'index', label: 'Overview' }] },
      { label: 'Test an agent', items: [{ autogenerate: { directory: 'guides' } }] },
      { label: 'Reference', items: [{ autogenerate: { directory: 'reference' } }] },
    ],
    customCss: ['./src/theme.css'],
  })]
})
