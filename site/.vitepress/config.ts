import { defineConfig } from 'vitepress'

export default defineConfig({
  lang: 'zh-CN',
  title: 'AI Workbench v2',
  description: '本地优先的 AI 工作台：文件 / 检索 / 问答 / 租户计费 / 联邦世界',
  srcDir: './docs',
  cleanUrls: true,
  themeConfig: {
    nav: [
      { text: '指南', link: '/guide/getting-started' },
      { text: 'API', link: '/api/overview' },
      { text: '宇宙', link: '/universe/federation' },
      { text: '客户端', link: '/clients/extension' },
    ],
    sidebar: [
      {
        text: '指南',
        items: [
          { text: '快速开始', link: '/guide/getting-started' },
          { text: '工作台', link: '/guide/workbench' },
          { text: '架构', link: '/guide/architecture' },
          { text: '部署', link: '/guide/deployment' },
          { text: '常见问题', link: '/guide/faq' },
        ],
      },
      { text: 'API', items: [{ text: '约定与错误码', link: '/api/overview' }] },
      {
        text: '宇宙联邦',
        items: [
          { text: '世界与事件链', link: '/universe/federation' },
          { text: 'DHT 与中继', link: '/universe/dht' },
          { text: 'Fork 语义', link: '/universe/fork' },
        ],
      },
      {
        text: '客户端',
        items: [
          { text: '浏览器扩展', link: '/clients/extension' },
          { text: 'CLI', link: '/clients/cli' },
          { text: 'MCP', link: '/clients/mcp' },
        ],
      },
    ],
    outline: { level: [2, 3] },
    docFooter: { prev: '上一页', next: '下一页' },
    darkModeSwitchLabel: '主题',
    returnToTopLabel: '回到顶部',
  },
})
