const { createProxyMiddleware } = require('http-proxy-middleware');

module.exports = function(app) {
  app.use(
    '/api',
    createProxyMiddleware({
    //   target: ' http://0.0.0.0:8000', // 替换为你的后端实际地址
      target: 'https://mistakingly-lucid-lorenza.ngrok-free.dev', // 替换为你的后端实际地址
      changeOrigin: true,
    })
  );
};